"""Native serialization and one-way browser projection; UI never writes history."""
from __future__ import annotations
import json
from typing import Any
from pydantic_ai import ModelMessagesTypeAdapter
from pydantic_ai.messages import (ModelMessage, ModelRequest, ModelResponse, RetryPromptPart,
    ThinkingPart, SystemPromptPart, TextContent, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart)
from agent.attachments.Attachment import imageRefsFromToolMetadata


def historyToJson(history: list[ModelMessage]) -> str:
    return ModelMessagesTypeAdapter.dump_json(history).decode("utf-8")


def historyFromJson(value: str) -> list[ModelMessage]:
    return ModelMessagesTypeAdapter.validate_json(value)


def userPromptTextAndIds(content: Any) -> tuple[str, list[str]]:
    if isinstance(content, str):
        return content, []
    text, ids = [], []
    for item in content:
        if isinstance(item, str):
            text.append(item)
        elif isinstance(item, TextContent):
            text.append(item.content)
            if isinstance(item.metadata, dict):
                ids.extend(str(value) for value in item.metadata.get("attachment_ids", []))
    return "".join(text), list(dict.fromkeys(ids))


def historyToMessages(history: list[ModelMessage]) -> list[dict[str, Any]]:
    """Project public cards without mutating or stripping native capability parts."""
    output = []
    for message in history:
        row_start = len(output)
        metadata = message.metadata or {}
        for part in message.parts:
            if isinstance(part, SystemPromptPart):
                if part.content.startswith("[Attachment id="):
                    output.append({"type": "system", "role": "system", "content": part.content})
            elif isinstance(part, UserPromptPart):
                text, ids = userPromptTextAndIds(part.content)
                if text.strip() or ids:
                    output.append({"type": "user", "role": "user", "content": text, "attachment_ids": ids})
            elif isinstance(part, ThinkingPart):
                if metadata.get("run_activity"):
                    output.append({"type": "thinking", "content": ""})
            elif isinstance(part, TextPart):
                output.append({"type": "error" if metadata.get("error") else "assistant", "role": "assistant", "content": part.content, **({"ui_message":metadata["error_ui"]} if metadata.get("error") and isinstance(metadata.get("error_ui"),dict) else {})})
            elif isinstance(part, ToolCallPart):
                output.append({"type": "tool_call", "role": "assistant", "content": "", "tool_name": part.tool_name,
                    "tool_call_id": part.tool_call_id, "arguments": part.args_as_dict()})
            elif isinstance(part, (ToolReturnPart, RetryPromptPart)):
                value = part.content if isinstance(part.content, str) else json.dumps(part.content, ensure_ascii=False, separators=(",", ":"), default=str)
                output.append({"type": "tool_result", "role": "tool", "content": value, "result": value,
                    "tool_name": part.tool_name or "", "tool_call_id": part.tool_call_id,
                    "is_error": isinstance(part, RetryPromptPart) or part.outcome != "success"})
                if isinstance(part, ToolReturnPart):
                    for image in imageRefsFromToolMetadata(part.metadata):
                        output.append({"type": "image", "role": "tool", **image})
        activity = metadata.get("run_activity")
        if activity:
            final = metadata.get("run_final_text")
            text_rows = [row for row in output[row_start:] if row["type"] == "assistant"]
            for row in output[row_start:]:
                row["run"] = activity
                row["run_id"] = activity["run_id"]
                if row["type"] == "assistant":
                    row["phase"] = "process"
            if final is not None:
                for row in text_rows:
                    output.remove(row)
                output.append({"type": "assistant", "role": "assistant", "content": final,
                               "phase": "final", "run_id": activity["run_id"], "run": activity})
    return output
