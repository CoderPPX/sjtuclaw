import base64
import json
from typing import Any, Iterator

from openai.types.chat import ChatCompletion

from agent.providers.ProviderAdapter import ProviderAdapter
from agent.runtime.Messages import BaseMessage, ToolCallMessage, ToolResultMessage, UserMessage
from agent.runtime.ChatResponse import ChatResponse, GeneratedImage, StreamDelta
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall


def _imgField(img: Any, name: str) -> Any:
    if isinstance(img, dict):
        return img.get(name)
    return getattr(img, name, None)


def _extractImages(raw: Any) -> list[GeneratedImage]:
    """Extract generated images from an OpenAI-compatible response field.

    Handles ``message.images`` (list of {b64_json,url,mime_type}) as emitted by
    some image-generation chat models. Markdown image refs in ``content`` are
    rendered directly by the frontend (M1) and need no extraction here.
    """
    images: list[GeneratedImage] = []
    if not raw:
        return images
    for img in raw:
        b64 = _imgField(img, "b64_json")
        url = _imgField(img, "url")
        mime = _imgField(img, "mime_type") or _imgField(img, "mime") or "image/png"
        if b64:
            try:
                images.append(GeneratedImage(mime_type=mime, data=base64.b64decode(b64)))
            except Exception:
                continue
        elif url:
            images.append(GeneratedImage(mime_type=mime, url=url))
    return images


class OpenAIAdapter(ProviderAdapter):
    """Adapter for OpenAI-compatible APIs."""

    def buildRequest(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict[str, Any]:
        provider_messages = []
        pending_tool_calls: list[dict] = []
        pending_tool_content: str | None = None

        def flushToolCalls() -> None:
            nonlocal pending_tool_content
            if not pending_tool_calls:
                return
            provider_messages.append({
                "role": "assistant",
                "content": pending_tool_content,
                "tool_calls": list(pending_tool_calls),
            })
            pending_tool_calls.clear()
            pending_tool_content = None

        for msg in messages:
            if isinstance(msg, ToolCallMessage):
                if msg.content and pending_tool_content is None:
                    pending_tool_content = msg.content
                pending_tool_calls.append({
                    "id": msg.tool_call_id,
                    "type": "function",
                    "function": {
                        "name": msg.tool_name,
                        "arguments": json.dumps(msg.arguments),
                    },
                })
            elif isinstance(msg, ToolResultMessage):
                flushToolCalls()
                provider_messages.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": msg.result,
                })
            elif isinstance(msg, UserMessage) and msg.images:
                flushToolCalls()
                content: list[dict] = []
                if msg.content:
                    content.append({"type": "text", "text": msg.content})
                for img in msg.images:
                    data_url = ("data:" + img.mime_type + ";base64,"
                                + base64.b64encode(img.data).decode("ascii"))
                    content.append({"type": "image_url", "image_url": {"url": data_url}})
                provider_messages.append({"role": msg.role, "content": content})
            else:
                flushToolCalls()
                provider_messages.append({"role": msg.role, "content": msg.content})

        flushToolCalls()

        result: dict = {"messages": provider_messages}
        if tool_definitions:
            result["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": td.name,
                        "description": td.description,
                        "parameters": td.parameters,
                    },
                }
                for td in tool_definitions
            ]
        return result

    def parseResponse(self, response: Any) -> ChatResponse:
        if not isinstance(response, ChatCompletion):
            return ChatResponse(assistant_message=str(response))

        choice = response.choices[0]
        message = choice.message

        tool_calls: list[ToolCall] = []
        if message.tool_calls:
            for tc in message.tool_calls:
                try:
                    arguments = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    arguments = {}
                tool_calls.append(ToolCall(
                    tool_call_id=tc.id,
                    tool_name=tc.function.name,
                    arguments=arguments,
                ))

        stop_reason = "stop"
        if choice.finish_reason == "tool_calls":
            stop_reason = "tool_use"
        elif choice.finish_reason == "length":
            stop_reason = "max_tokens"

        images = _extractImages(getattr(message, "images", None))

        return ChatResponse(
            assistant_message=message.content or "",
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            images=images,
        )

    def parseStream(self, stream: Any) -> Iterator[StreamDelta]:
        """Yield StreamDelta chunks from an OpenAI streaming iterator.

        Text deltas are yielded as they arrive. Tool-call arguments arrive
        in fragments indexed by `index`; we accumulate them and emit one
        StreamDelta per tool call after the stream ends, followed by "done".
        """
        tool_acc: dict[int, dict[str, Any]] = {}
        finish_reason: str = "stop"
        for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            choice = choices[0]
            delta = getattr(choice, "delta", None)
            if delta is not None:
                # Text content
                content = getattr(delta, "content", None)
                if content:
                    yield StreamDelta(type="text", text=content)
                # Tool-call fragments
                tcs = getattr(delta, "tool_calls", None)
                if tcs:
                    for tc in tcs:
                        idx = tc.index if tc.index is not None else 0
                        slot = tool_acc.setdefault(idx, {"id": "", "name": "", "args": ""})
                        if tc.id:
                            slot["id"] = tc.id
                        fn = getattr(tc, "function", None)
                        if fn is not None:
                            if fn.name:
                                slot["name"] = fn.name
                            if fn.arguments:
                                slot["args"] += fn.arguments
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason

        # Emit accumulated tool calls
        for idx in sorted(tool_acc):
            slot = tool_acc[idx]
            try:
                args = json.loads(slot["args"]) if slot["args"] else {}
            except json.JSONDecodeError:
                args = {}
            yield StreamDelta(
                type="tool_call",
                tool_call_id=slot["id"] or f"call_{idx}",
                tool_name=slot["name"],
                arguments=args,
            )

        stop = "tool_use" if finish_reason == "tool_calls" else "end_turn"
        if finish_reason == "length":
            stop = "max_tokens"
        yield StreamDelta(type="done", stop_reason=stop)
