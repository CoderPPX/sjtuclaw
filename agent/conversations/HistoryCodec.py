"""Conversion between the legacy message protocol and PydanticAI history."""

from __future__ import annotations

import json
from typing import Any

from agent.runtime.Messages import (
    AssistantMessage,
    BaseMessage,
    SystemMessage,
    ToolCallMessage,
    ToolResultMessage,
    UserMessage,
)

try:
    from pydantic_ai import ModelMessagesTypeAdapter
    from pydantic_ai.messages import (
        ModelMessage,
        ModelRequest,
        ModelResponse,
        SystemPromptPart,
        TextContent,
        TextPart,
        ToolCallPart,
        ToolReturnPart,
        UserPromptPart,
        BinaryContent,
    )
except ImportError:  # pragma: no cover - dependency is required by new backend
    ModelMessagesTypeAdapter = None  # type: ignore[assignment]
    ModelMessage = Any  # type: ignore[misc,assignment]
    ModelRequest = ModelResponse = SystemPromptPart = TextContent = TextPart = None
    ToolCallPart = ToolReturnPart = UserPromptPart = BinaryContent = None


def _requirePydanticAI() -> None:
    if ModelMessagesTypeAdapter is None:
        raise RuntimeError(
            "pydantic-ai-slim is required for PydanticAI history operations"
        )


def legacyMessagesToHistory(messages: list[BaseMessage]) -> list[ModelMessage]:
    """Convert legacy messages while preserving provider tool pairing.

    The old protocol stores each tool call as a separate assistant message and
    each result as a separate tool message. PydanticAI expects assistant tool
    calls grouped in one ModelResponse and tool returns grouped in the next
    ModelRequest, so this conversion deliberately groups adjacent roles.
    """
    _requirePydanticAI()
    request_parts: list[Any] = []
    response_parts: list[Any] = []
    converted: list[ModelMessage] = []

    def flushRequest() -> None:
        nonlocal request_parts
        if request_parts:
            converted.append(ModelRequest(parts=list(request_parts)))
            request_parts = []

    def flushResponse() -> None:
        nonlocal response_parts
        if response_parts:
            converted.append(ModelResponse(parts=list(response_parts)))
            response_parts = []

    for message in messages:
        if isinstance(message, SystemMessage):
            flushResponse()
            request_parts.append(SystemPromptPart(content=message.content))
        elif isinstance(message, UserMessage):
            flushResponse()
            if message.attachmentIds:
                request_parts.append(
                    UserPromptPart(
                        content=[
                            TextContent(
                                content=message.content,
                                metadata={
                                    "attachment_ids": list(message.attachmentIds)
                                },
                            )
                        ]
                    )
                )
            else:
                request_parts.append(UserPromptPart(content=message.content))
        elif isinstance(message, ToolCallMessage):
            flushRequest()
            if message.content and not response_parts:
                response_parts.append(TextPart(content=message.content))
            response_parts.append(
                ToolCallPart(
                    tool_name=message.toolName,
                    args=message.arguments,
                    tool_call_id=message.toolCallId,
                )
            )
        elif isinstance(message, AssistantMessage):
            flushRequest()
            if message.content:
                response_parts.append(TextPart(content=message.content))
        elif isinstance(message, ToolResultMessage):
            flushResponse()
            request_parts.append(
                ToolReturnPart(
                    tool_name=message.toolName,
                    content=message.result,
                    tool_call_id=message.toolCallId,
                    outcome="failed" if message.isError else "success",
                )
            )
        else:
            flushResponse()
            request_parts.append(UserPromptPart(content=message.content))

    flushResponse()
    flushRequest()
    return ModelMessagesTypeAdapter.validate_python(
        ModelMessagesTypeAdapter.dump_python(converted)
    )


def historyToJson(history: list[ModelMessage]) -> str:
    _requirePydanticAI()
    return ModelMessagesTypeAdapter.dump_json(history).decode("utf-8")


def historyFromJson(value: str) -> list[ModelMessage]:
    _requirePydanticAI()
    return ModelMessagesTypeAdapter.validate_json(value)


def historyToLegacyMessages(history: list[ModelMessage]) -> list[BaseMessage]:
    """Project PydanticAI history back to the existing internal/UI model.

    This is a temporary migration boundary. It lets the new runner operate
    against the existing stores while the SQLite-backed domain is introduced;
    the legacy message classes are removed after all callers switch to the
    repository projection.
    """
    _requirePydanticAI()
    messages: list[BaseMessage] = []
    for message in history:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, SystemPromptPart):
                    messages.append(SystemMessage(content=part.content))
                elif isinstance(part, UserPromptPart):
                    content = part.content
                    if isinstance(content, str):
                        messages.append(UserMessage(content=content))
                    else:
                        text_parts: list[str] = []
                        attachment_ids: list[str] = []
                        for item in content:
                            if isinstance(item, TextContent):
                                text_parts.append(item.content)
                                metadata = item.metadata
                                if isinstance(metadata, dict):
                                    attachment_ids.extend(
                                        str(value)
                                        for value in metadata.get("attachment_ids", [])
                                    )
                        messages.append(
                            UserMessage(
                                content="".join(text_parts),
                                attachment_ids=attachment_ids,
                            )
                        )
                elif isinstance(part, ToolReturnPart):
                    result = str(part.content)
                    messages.append(
                        ToolResultMessage(
                            content=result,
                            tool_call_id=part.tool_call_id,
                            tool_name=part.tool_name,
                            result=result,
                            is_error=part.outcome != "success",
                        )
                    )
        elif isinstance(message, ModelResponse):
            for part in message.parts:
                if isinstance(part, TextPart):
                    messages.append(AssistantMessage(content=part.content))
                elif isinstance(part, ToolCallPart):
                    args = part.args
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except (TypeError, ValueError):
                            args = {}
                    messages.append(
                        ToolCallMessage(
                            content="",
                            tool_call_id=part.tool_call_id,
                            tool_name=part.tool_name,
                            arguments=args if isinstance(args, dict) else {},
                        )
                    )
    return messages
