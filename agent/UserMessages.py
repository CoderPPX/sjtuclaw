"""Language-neutral display descriptors; native content and protocols stay intact."""
from __future__ import annotations

from typing import Any


class LocalizedText(str):
    """Keep the original diagnostic string plus an explicit display descriptor."""
    code: str
    params: dict[str, Any]

    def __new__(cls, code: str, text: str, **params: Any) -> LocalizedText:
        value = super().__new__(cls, text)
        value.code = code
        value.params = params
        return value

    def __getnewargs_ex__(self) -> tuple[tuple[str, str], dict[str, Any]]:
        return (self.code, str(self)), self.params


def messageDescriptor(value: Any) -> dict[str, Any] | None:
    if isinstance(value, LocalizedText):
        return {"code": value.code, "params": value.params}
    return None


def errorDescriptor(error: BaseException, fallback: str = "errors.requestFailed") -> dict[str, Any]:
    """Use exception types/explicit descriptors, never matching English sentences."""
    import httpx
    from pydantic import ValidationError

    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for value in current.args:
            descriptor = messageDescriptor(value)
            if descriptor is not None:
                return descriptor
        detail = messageDescriptor(getattr(current, "detail", None))
        if detail is not None:
            return detail
        if isinstance(current, ValidationError):
            for item in current.errors(include_input=False, include_url=False):
                nested = (item.get("ctx") or {}).get("error")
                if isinstance(nested, BaseException):
                    descriptor = errorDescriptor(nested, "errors.validation")
                    if descriptor["code"] != "errors.validation":
                        return descriptor
            return {"code": "errors.validation", "params": {}}
        if isinstance(current, (TimeoutError, httpx.TimeoutException)):
            return {"code": "errors.timeout", "params": {}}
        status = getattr(current, "status_code", None)
        if status is None:
            status = getattr(getattr(current, "response", None), "status_code", None)
        if status == 429:
            return {"code": "errors.rateLimit", "params": {}}
        if status in (408, 504):
            return {"code": "errors.timeout", "params": {}}
        current = current.__cause__ or current.__context__
    return {"code": fallback, "params": {}}


def fieldDescriptor(name: str) -> dict[str, Any] | str:
    keys = {
        "max_tool_calls_per_run": "runtime.maxToolCalls",
        "max_model_requests_per_run": "runtime.maxRequests",
        "command_timeout_seconds": "runtime.commandTimeout",
        "agent_run_timeout_seconds": "runtime.runTimeout",
        "context_size": "settings.contextSize",
        "compaction_threshold": "settings.compactionThreshold",
        "max_tokens": "settings.maxOutputTokens",
        "max_total_tokens_per_run": "runtime.totalTokens",
        "max_concurrent_runs": "runtime.concurrency",
        "model_request_timeout_seconds": "runtime.modelTimeout",
        "api_key": "providers.apiKey",
        "base_url": "providers.baseUrl",
        "name": "providers.name",
        "title": "common.title",
        "prompt": "tasks.prompt",
        "workspace": "workspace.directory",
        "shell": "settings.shell",
    }
    return {"code": keys[name], "params": {}} if name in keys else name


def errorText(error: BaseException, fallback: str = "errors.requestFailed") -> LocalizedText:
    descriptor = errorDescriptor(error, fallback)
    return LocalizedText(descriptor["code"], str(error), **descriptor["params"])


def joinMessages(values: list[str]) -> str:
    """Keep compact command rows while their individual labels remain localizable."""
    if not values:
        return ""
    result = values[0]
    for value in values[1:]:
        result = LocalizedText("common.join", f"{result} · {value}",
                               left=messageDescriptor(result) or result,
                               right=messageDescriptor(value) or value)
    return result
