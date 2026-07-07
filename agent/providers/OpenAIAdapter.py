import json
from typing import Any, Iterator

from openai.types.chat import ChatCompletion

from agent.providers.ProviderAdapter import ProviderAdapter
from agent.runtime.Messages import BaseMessage, ToolCallMessage, ToolResultMessage
from agent.runtime.ChatResponse import ChatResponse, StreamDelta
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall


class OpenAIAdapter(ProviderAdapter):
    """Adapter for OpenAI-compatible APIs."""

    def buildRequest(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict[str, Any]:
        provider_messages = []
        for msg in messages:
            if isinstance(msg, ToolCallMessage):
                provider_messages.append({
                    "role": "assistant",
                    "content": msg.content or None,
                    "tool_calls": [{
                        "id": msg.tool_call_id,
                        "type": "function",
                        "function": {
                            "name": msg.tool_name,
                            "arguments": json.dumps(msg.arguments),
                        },
                    }],
                })
            elif isinstance(msg, ToolResultMessage):
                provider_messages.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": msg.result,
                })
            else:
                provider_messages.append({"role": msg.role, "content": msg.content})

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

        return ChatResponse(
            assistant_message=message.content or "",
            tool_calls=tool_calls,
            stop_reason=stop_reason,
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
