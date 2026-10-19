"""Native serialization and one-way browser projection; UI never writes history."""
from __future__ import annotations
import json
from typing import Any
from pydantic_ai import ModelMessagesTypeAdapter
from pydantic_ai.messages import (ModelMessage, ModelRequest, ModelResponse, RetryPromptPart,
    ThinkingPart, SystemPromptPart, TextContent, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart)
from agent.attachments.Attachment import imageRefsFromToolMetadata
from agent.UserMessages import redactError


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
    call_runs: dict[str, Any] = {}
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
                is_error = bool(metadata.get("error"))
                descriptor = metadata.get("error_ui")
                if is_error and isinstance(descriptor, dict):
                    descriptor = {**descriptor, **{key: redactError(descriptor[key])
                        for key in ("message", "detail") if isinstance(descriptor.get(key), str)}}
                output.append({"type": "error" if is_error else "assistant", "role": "assistant",
                    "content": redactError(part.content) if is_error else part.content,
                    **({"ui_message": descriptor} if is_error and isinstance(descriptor, dict) else {})})
            elif isinstance(part, ToolCallPart):
                call_runs[part.tool_call_id] = metadata.get("run_activity")
                output.append({"type": "tool_call", "role": "assistant", "content": "", "tool_name": part.tool_name,
                    "tool_call_id": part.tool_call_id, "arguments": part.args_as_dict()})
            elif isinstance(part, (ToolReturnPart, RetryPromptPart)):
                if isinstance(part, RetryPromptPart) and (not part.tool_name or part.tool_call_id not in call_runs):
                    continue
                value = part.content if isinstance(part.content, str) else json.dumps(part.content, ensure_ascii=False, separators=(",", ":"), default=str)
                output.append({"type": "tool_result", "role": "tool", "content": value, "result": value,
                    "tool_name": part.tool_name or "", "tool_call_id": part.tool_call_id,
                    "is_error": isinstance(part, RetryPromptPart) or part.outcome != "success",
                    **({"_origin_run":call_runs[part.tool_call_id]} if part.tool_call_id in call_runs else {})})
                if isinstance(part, ToolReturnPart):
                    for image in imageRefsFromToolMetadata(part.metadata):
                        output.append({"type": "image", "role": "tool", **image})
        activity = metadata.get("run_activity")
        if activity:
            final = metadata.get("run_final_text")
            for row in output[row_start:]:
                origin = row.pop("_origin_run", activity)
                if origin:
                    row["run"] = origin
                    row["run_id"] = origin["run_id"]
                if row["type"] == "assistant":
                    row["phase"] = "process"
            if final is not None:
                output[row_start:] = [row for row in output[row_start:] if row["type"] != "assistant"]
                output.append({"type": "assistant", "role": "assistant", "content": final,
                               "phase": "final", "run_id": activity["run_id"], "run": activity})
        else:
            for row in output[row_start:]:
                origin = row.pop("_origin_run", None)
                if origin:
                    row["run"], row["run_id"] = origin, origin["run_id"]
    return output
