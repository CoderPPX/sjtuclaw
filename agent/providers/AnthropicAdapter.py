import base64
from typing import Any, Iterator

from anthropic.types import Message

from agent.providers.ProviderAdapter import ProviderAdapter
from agent.runtime.Messages import BaseMessage, SystemMessage, ToolCallMessage, ToolResultMessage, UserMessage
from agent.runtime.ChatResponse import ChatResponse, StreamDelta
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall


class AnthropicAdapter(ProviderAdapter):
    """Adapter for Anthropic-compatible APIs."""

    def buildRequest(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict[str, Any]:
        system_parts: list[str] = []
        provider_messages: list[dict] = []
        pending_tool_use_blocks: list[dict] = []
        pending_tool_texts: list[str] = []
        pending_tool_result_blocks: list[dict] = []

        def flushToolUses() -> None:
            if not pending_tool_use_blocks:
                return
            blocks: list[dict] = []
            for text in pending_tool_texts:
                blocks.append({"type": "text", "text": text})
            blocks.extend(pending_tool_use_blocks)
            provider_messages.append({
                "role": "assistant",
                "content": blocks,
            })
            pending_tool_use_blocks.clear()
            pending_tool_texts.clear()

        def flushToolResults() -> None:
            if not pending_tool_result_blocks:
                return
            provider_messages.append({
                "role": "user",
                "content": list(pending_tool_result_blocks),
            })
            pending_tool_result_blocks.clear()

        for msg in messages:
            if isinstance(msg, SystemMessage):
                system_parts.append(msg.content)
            elif isinstance(msg, ToolCallMessage):
                flushToolResults()
                if msg.content and msg.content not in pending_tool_texts:
                    pending_tool_texts.append(msg.content)
                pending_tool_use_blocks.append({
                    "type": "tool_use",
                    "id": msg.tool_call_id,
                    "name": msg.tool_name,
                    "input": msg.arguments,
                })
            elif isinstance(msg, ToolResultMessage):
                flushToolUses()
                pending_tool_result_blocks.append({
                    "type": "tool_result",
                    "tool_use_id": msg.tool_call_id,
                    "content": msg.result,
                })
            elif isinstance(msg, UserMessage) and msg.images:
                flushToolUses()
                flushToolResults()
                blocks: list[dict] = []
                for img in msg.images:
                    blocks.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": img.mime_type,
                            "data": base64.b64encode(img.data).decode("ascii"),
                        },
                    })
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                provider_messages.append({"role": "user", "content": blocks})
            else:
                flushToolUses()
                flushToolResults()
                provider_messages.append({"role": msg.role, "content": msg.content})

        flushToolUses()
        flushToolResults()

        result: dict = {"messages": provider_messages}
        if system_parts:
            result["system"] = "\n\n".join(system_parts)

        if tool_definitions:
            result["tools"] = [
                {
                    "name": td.name,
                    "description": td.description,
                    "input_schema": td.parameters,
                }
                for td in tool_definitions
            ]
        return result

    def parseResponse(self, response: Any) -> ChatResponse:
        if not isinstance(response, Message):
            return ChatResponse(assistant_message=str(response))

        tool_calls: list[ToolCall] = []
        text_parts: list[str] = []

        for block in response.content:
            if hasattr(block, "type"):
                if block.type == "text" and hasattr(block, "text") and block.text:
                    text_parts.append(block.text)
                if block.type == "tool_use":
                    tool_calls.append(ToolCall(
                        tool_call_id=block.id,
                        tool_name=block.name,
                        arguments=dict(block.input) if hasattr(block, "input") else {},
                    ))

        stop_reason = "end_turn"
        if response.stop_reason == "tool_use":
            stop_reason = "tool_use"
        elif response.stop_reason == "max_tokens":
            stop_reason = "max_tokens"

        return ChatResponse(
            assistant_message="".join(text_parts),
            tool_calls=tool_calls,
            stop_reason=stop_reason,
        )

    def parseStream(self, stream: Any) -> Iterator[StreamDelta]:
        """Yield StreamDelta chunks from an Anthropic MessageStream.

        Text is streamed live via text_stream. Tool-use blocks are not part
        of the text stream; after it ends we read the final message and emit
        one StreamDelta per tool_use block, then "done".
        """
        # Stream text incrementally
        for text in stream.text_stream:
            if text:
                yield StreamDelta(type="text", text=text)

        # Tool calls + stop reason from the final assembled message
        final = stream.get_final_message()
        for block in getattr(final, "content", []) or []:
            btype = getattr(block, "type", None)
            if btype == "tool_use":
                yield StreamDelta(
                    type="tool_call",
                    tool_call_id=block.id,
                    tool_name=block.name,
                    arguments=dict(block.input) if hasattr(block, "input") else {},
                )

        sr = getattr(final, "stop_reason", "end_turn")
        stop = "tool_use" if sr == "tool_use" else ("max_tokens" if sr == "max_tokens" else "end_turn")
        yield StreamDelta(type="done", stop_reason=stop)
