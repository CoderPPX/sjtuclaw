"""One model-visible result budget, preserving structured prefixes and images."""
from __future__ import annotations

import json
from dataclasses import replace
from typing import Any
from pydantic_ai import ToolReturn, BinaryContent, ToolFailed
from pydantic_ai.messages import TextContent
from pydantic_core import to_jsonable_python

DEFAULT_TOOL_RESULT_MAX_CHARS = 20_000


def serialize(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _prefix(value: Any, budget: int) -> Any:
    if len(serialize(value)) <= budget:
        return value
    if isinstance(value, str):
        lo, hi = 0, len(value)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if len(serialize(value[:mid])) <= budget:
                lo = mid
            else:
                hi = mid - 1
        return value[:lo]
    if isinstance(value, (list, dict)):
        result: Any = [] if isinstance(value, list) else {}
        items = enumerate(value) if isinstance(value, list) else value.items()
        for key, item in items:
            overhead = (1 if result else 0) + (len(serialize(str(key))) + 1 if isinstance(value, dict) else 0)
            available = budget - len(serialize(result)) - overhead
            if available < min(len(serialize(item)), 2):
                break
            if not isinstance(item, (str, list, dict)) and len(serialize(item)) > available:
                break
            bounded = _prefix(item, available)
            if isinstance(result, list):
                result.append(bounded)
            else:
                result[str(key)] = bounded
            if bounded != item:
                break
        return result
    return None


def limitResult(value: Any, *, truncated: bool = False, budget: int = DEFAULT_TOOL_RESULT_MAX_CHARS) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (dict, list)):
                value = parsed
        except (ValueError, TypeError):
            pass
    if isinstance(value, dict) and set(value) == {"truncated", "content"} and isinstance(value["truncated"], bool):
        truncated |= value["truncated"]
        value = value["content"]
    try:
        value = to_jsonable_python(value)
    except (ValueError, TypeError) as error:
        raise ToolFailed(f"Tool result cannot be serialized: {type(value).__name__}") from error
    if isinstance(value, str):
        bounded = value[:budget]
    else:
        try:
            bounded = _prefix(value, budget)
        except (ValueError, TypeError, RecursionError) as error:
            raise ToolFailed("Tool result is not valid bounded JSON") from error
    return {"truncated": truncated or bounded != value, "content": bounded}


def normalizeResult(value: Any) -> Any:
    if isinstance(value, BinaryContent):
        return ToolReturn(return_value=limitResult(None), content=[value])
    if isinstance(value, ToolReturn):
        # Extra textual content shares the budget; binary native content stays intact.
        extra = value.content
        parts = [extra] if isinstance(extra, str) else list(extra or [])
        text = [p if isinstance(p, str) else p.content for p in parts if isinstance(p, (str, TextContent))]
        payload = value.return_value
        if text:
            payload = {"result": payload, "text": text}
        bounded = limitResult(payload)
        metadata = {**(value.metadata or {}), "truncated": bounded["truncated"]}
        return replace(value, return_value=bounded, metadata=metadata, content=[p for p in parts if not isinstance(p, (str, TextContent))])
    return limitResult(value)
