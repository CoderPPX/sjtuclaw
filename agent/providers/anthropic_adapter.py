import json
from typing import Any, cast

from anthropic.types import Message, ContentBlock

from agent.providers.adapter import ProviderAdapter
from agent.runtime.messages import BaseMessage, SystemMessage, UserMessage, AssistantMessage, ToolCallMessage, ToolResultMessage
from agent.runtime.chat_response import ChatResponse
from agent.tools.tool_definition import ToolDefinition
from agent.tools.tool_call import ToolCall


class AnthropicAdapter(ProviderAdapter):
    """Adapter for Anthropic-compatible APIs."""

    def buildRequest(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict:
        system_parts: list[str] = []
        provider_messages: list[dict] = []

        for msg in messages:
            if isinstance(msg, SystemMessage):
                system_parts.append(msg.content)
            elif isinstance(msg, ToolCallMessage):
                blocks: list[dict] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                blocks.append({
                    "type": "tool_use",
                    "id": msg.tool_call_id,
                    "name": msg.tool_name,
                    "input": msg.arguments,
                })
                provider_messages.append({
                    "role": "assistant",
                    "content": blocks,
                })
            elif isinstance(msg, ToolResultMessage):
                provider_messages.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": msg.tool_call_id,
                        "content": msg.result,
                    }],
                })
            else:
                provider_messages.append({"role": msg.role, "content": msg.content})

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
