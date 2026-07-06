import json
from typing import Any

from openai.types.chat import ChatCompletion

from agent.providers.adapter import ProviderAdapter
from agent.runtime.messages import BaseMessage, UserMessage, AssistantMessage, SystemMessage, ToolCallMessage, ToolResultMessage
from agent.runtime.chat_response import ChatResponse
from agent.tools.tool_definition import ToolDefinition
from agent.tools.tool_call import ToolCall


class OpenAIAdapter(ProviderAdapter):
    """Adapter for OpenAI-compatible APIs."""

    def buildRequest(
        self,
        messages: list[BaseMessage],
        tool_definitions: list[ToolDefinition] | None = None,
    ) -> dict:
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
