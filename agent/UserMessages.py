"""Language-neutral display descriptors; native content and protocols stay intact."""
from __future__ import annotations

import json
import re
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


def redactError(value: Any) -> str:
    """Keep diagnostic prose while removing credential values from display copies."""
    text = str(value)
    # Quoted JSON/Python mappings, headers, query strings and common SDK keys.
    names = r"(?:api[_-]?key|authorization|proxy-authorization|cookie|set-cookie|access[_-]?token|refresh[_-]?token|password|secret|token)"
    text = re.sub(rf"(?i)((?:\\?[\"'])?\b{names}(?:\\?[\"'])?\s*[:=]\s*)(\\?[\"'])(.*?)\2",
                  lambda m: m[1] + m[2] + "[redacted]" + m[2], text, flags=re.S)
    text = re.sub(r"(?im)((?:proxy-)?authorization\s*[:=]\s*)[^\r\n]+", r"\1[redacted]", text)
    text = re.sub(r"(?im)((?:set-)?cookie\s*[:=]\s*)[^\r\n]+", r"\1[redacted]", text)
    text = re.sub(rf"(?i)(\b{names}\s*[=:]\s*)[^\s&;,}}\"']+", r"\1[redacted]", text)
    text = re.sub(r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9+/_.=~-]+", "[redacted]", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]+", "[redacted]", text)
    return re.sub(r"(https?://)[^/\s@]+@", r"\1[redacted]@", text)


def _upstreamMessage(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("error", "message", "detail"):
            if key in value:
                result = _upstreamMessage(value[key])
                if result:
                    return result
        return ""
    if not isinstance(value, str) or not value.strip():
        return ""
    # Providers sometimes wrap the original JSON in another SDK's error prose.
    decoder = json.JSONDecoder()
    for text in (value, value.replace("\\n", "\n")):
        for match in re.finditer(r"\{", text):
            try:
                nested, _ = decoder.raw_decode(text[match.start():])
            except ValueError:
                continue
            result = _upstreamMessage(nested)
            if result:
                return result
    return value.strip()


def errorDetails(error: BaseException) -> dict[str, str]:
    """A concise upstream reason plus full sanitized prose, without a traceback."""
    seen: set[int] = set()
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    status = None
    reason = ""
    for item in chain:
        status = status or getattr(item, "status_code", None) or getattr(getattr(item, "response", None), "status_code", None)
        body = getattr(item, "body", None)
        if body is None:
            response = getattr(item, "response", None)
            if response is not None and callable(getattr(response, "json", None)):
                try:
                    body = response.json()
                except (ValueError, RuntimeError):
                    pass
        reason = reason or _upstreamMessage(body)
    if not reason:
        item = chain[-1]
        reason = _upstreamMessage(getattr(item, "detail", None)) or str(item).strip() or type(item).__name__
    if status and not reason.startswith(f"HTTP {status}"):
        reason = f"HTTP {status} · {reason}"
    detail = "\n".join(dict.fromkeys(str(item).strip() or type(item).__name__ for item in chain))
    return {"message": redactError(reason), "detail": redactError(detail)}


def errorDescriptor(error: BaseException, fallback: str = "errors.requestFailed") -> dict[str, Any]:
    return {**_errorDescriptor(error, fallback), **errorDetails(error)}


def _errorDescriptor(error: BaseException, fallback: str = "errors.requestFailed") -> dict[str, Any]:
    """Use exception types/explicit descriptors, never matching English sentences."""
    import httpx
    import httpx2
    from pydantic import ValidationError

    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        descriptor = getattr(current, "ui_descriptor", None)
        if isinstance(descriptor, dict) and isinstance(descriptor.get("code"), str):
            return descriptor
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
        if isinstance(current, (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException)):
            return {"code": "errors.timeout", "params": {}}
        if isinstance(current, (httpx.RequestError, httpx2.RequestError)):
            return {"code": "errors.connectionUnavailable", "params": {}}
        status = getattr(current, "status_code", None)
        if status is None:
            status = getattr(getattr(current, "response", None), "status_code", None)
        if status == 402:
            return {"code": "errors.modelBalance", "params": {}}
        if status == 429:
            return {"code": "errors.rateLimit", "params": {}}
        if status in (408, 504):
            return {"code": "errors.timeout", "params": {}}
        current = current.__cause__ or current.__context__
    return {"code": fallback, "params": {}}


def fieldDescriptor(name: str) -> dict[str, Any] | str:
    keys = {
        "max_tool_calls_per_run": "runtime.maxToolCalls",
        "max_retries": "runtime.maxRetries",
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
    return LocalizedText(descriptor["code"], descriptor["detail"], **descriptor["params"])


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
