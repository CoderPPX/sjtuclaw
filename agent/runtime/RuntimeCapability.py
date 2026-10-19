"""Native request views and tool-result policy; canonical messages remain intact."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai._agent_graph import _clean_message_history
from pydantic_ai import ToolFailed, ModelRetry
from pydantic_ai.messages import ModelRequest, SystemPromptPart, TextPart, ThinkingPart, ToolCallPart, RetryPromptPart
from pydantic_ai.exceptions import UnexpectedModelBehavior, ContentFilterError
from datetime import datetime, timezone
from agent.runtime.StreamEvents import RunRetryEvent
from agent.UserMessages import errorDescriptor
from agent.runtime.RunDeps import toolPermission
from agent.runtime.ToolResultPolicy import normalizeResult
from agent.context.TokenEstimator import TokenEstimator
from agent.providers.ModelConfig import DEFAULT_MAX_OUTPUT_TOKENS


class RuntimeCapability(AbstractCapability):
    def __init__(self, owner: Any, manager: Any, config: Any, emit: Any, repository: Any = None,
                 *, run_id: str = "", max_retries: int = 3) -> None:
        self.repository = repository
        self.owner, self.manager, self.config, self.emit = owner, manager, config, emit
        self.prefix = list(owner.history[:owner.compacted_up_to])
        self.messages: list[Any] = []
        self.run_id, self.max_retries = run_id, max_retries
        self.started_at = datetime.now(timezone.utc)
        self.request_seq = 0
        self.responses: list[dict[str, Any]] = []
        self._seen_retries: set[tuple[str, str]] = set()
        self._stage = "preparing"

    async def before_model_request(self, ctx: Any, request_context: Any) -> Any:
        self.request_seq += 1
        self._stage = "model"
        if ctx.messages and isinstance(ctx.messages[-1], ModelRequest):
            for part in ctx.messages[-1].parts:
                if isinstance(part, RetryPromptPart) and not part.tool_name and part.timestamp >= self.started_at:
                    key = (part.tool_call_id, part.timestamp.isoformat())
                    if key not in self._seen_retries:
                        self._seen_retries.add(key)
                        self.emit(RunRetryEvent(self.run_id, self.request_seq, len(self._seen_retries), self.max_retries))
        return request_context

    async def after_model_request(self, ctx: Any, *, request_context: Any, response: Any) -> Any:
        self._stage = "response"
        text = sum(len(p.content) for p in response.parts if isinstance(p, TextPart))
        thinking = sum(len(p.content) for p in response.parts if isinstance(p, ThinkingPart))
        calls = sum(isinstance(p, ToolCallPart) for p in response.parts)
        has_text = any(isinstance(p, TextPart) and p.content.strip() for p in response.parts)
        self.responses.append({"request_seq": self.request_seq, "finish_reason": response.finish_reason,
            "text_chars": text, "thinking_chars": thinking, "tool_calls": calls,
            "has_text": has_text, "native_run_id": ctx.run_id, "model":response.model_name,
            "part_types": [p.part_kind for p in response.parts]})
        if (response.parts and all(isinstance(p, TextPart) for p in response.parts)
            and text and not has_text and response.finish_reason not in {"length", "content_filter"}):
            raise ModelRetry("Please return non-empty text or call a tool.")
        return response

    def diagnostics(self) -> dict[str, Any]:
        return {"source":"native_response", "max_retries":self.max_retries,
                "output_retries":len(self._seen_retries), "responses":self.responses}

    async def on_model_request_error(self, ctx: Any, *, request_context: Any, error: Exception) -> Any:
        self._stage = "model_error"
        status = getattr(error, "status_code", None)
        if status in (401, 403):
            error.ui_descriptor = {"code":"errors.modelAuth", "params":{}}
        elif status in (400, 422):
            error.ui_descriptor = {"code":"errors.modelRejected", "params":{}}
        raise error

    async def on_tool_validate_error(self, ctx: Any, *, call: Any, tool_def: Any, args: Any, error: Exception) -> Any:
        self._stage = "tool_validation"
        raise error

    def failureDescriptor(self, error: BaseException) -> dict[str, Any]:
        if isinstance(error, ContentFilterError):
            return {"code": "errors.modelFiltered", "params": {}}
        if isinstance(error, UnexpectedModelBehavior):
            last = self.responses[-1] if self.responses else {}
            if self._stage == "tool_validation":
                return {"code": "errors.toolRetryLimit", "params": {}}
            if self._stage == "response":
                if last.get("finish_reason") == "length":
                    return {"code": "errors.outputLength", "params": {}}
                if not last.get("has_text") and not last.get("tool_calls"):
                    return {"code": "errors.modelNoOutput", "params": {}}
        return errorDescriptor(error, "errors.agentFailed")

    def capture(self, messages: list[Any]) -> None:
        self.messages = list(messages)
        self.owner.history = [*self.prefix, *messages]

    async def wrap_tool_execute(self, ctx: Any, *, call: Any, tool_def: Any, args: Any, handler: Any) -> Any:
        mode = self.owner.approval_mode
        if self.repository is not None:
            current = await self.repository.get(self.owner.owner_type, self.owner.owner_id)
            if current is None:
                raise RuntimeError("Conversation was removed while execution was pending")
            mode = current.approval_mode
        try:
            with toolPermission(ctx.deps, mode):
                return await handler(args)
        except (ToolFailed, ModelRetry) as error:
            if isinstance(error, ModelRetry):
                self._stage = "tool_validation"
            text = str(error)
            if len(text) > 20000:
                raise type(error)(text[:20000] + "\ntruncated=true") from error
            raise

    async def after_tool_execute(self, ctx: Any, *, call: Any, tool_def: Any, args: Any, result: Any) -> Any:
        # Tool-search/reveal returns are native protocol objects, not business data.
        native_protocol = getattr(tool_def, "tool_kind", None) in {"tool-search", "capability-load"}
        native_result = type(result).__module__.startswith("pydantic_ai") and type(result).__name__ != "ToolReturn"
        if tool_def.kind == "output" or native_protocol or native_result:
            return result
        return normalizeResult(result)

    async def wrap_model_request(self, ctx: Any, *, request_context: Any, handler: Any) -> Any:
        self.capture(ctx.messages)
        config = self.config
        size = config.context_size if config else 1_000_000
        reserve = config.max_tokens if config else DEFAULT_MAX_OUTPUT_TOKENS
        limit = size - reserve - min(2048, max(1, size // 100))
        if limit < 1:
            raise RuntimeError("Context size cannot accommodate the model output budget")
        threshold = min(config.compaction_threshold if config else 900_000, limit)
        estimator = TokenEstimator()
        definitions = [d.__dict__ for d in request_context.model_request_parameters.function_tools]
        instructions = request_context.model_request_parameters.instruction_parts or []
        fixed = [ModelRequest(parts=[SystemPromptPart(content=str(p.content))]) for p in instructions]
        def view() -> list[Any]:
            summary = [ModelRequest(parts=[SystemPromptPart(content=f"[Summary] {self.owner.summary}")])] if self.owner.summary else []
            protocol = []
            for message in self.owner.history[:self.owner.compacted_up_to]:
                parts = [p for p in message.parts if getattr(p, "tool_kind", None) == "tool-search" or type(p).__name__ == "ToolAvailabilityDeltaPart"]
                if parts:
                    protocol.append(replace(message, parts=parts))
            return [*summary, *protocol, *self.owner.history[self.owner.compacted_up_to:]]
        active = view()
        if estimator.estimate([*fixed, *active], definitions) > threshold and self.manager:
            outcome = await asyncio.to_thread(self.manager.compactIfNeeded, self.owner, [*fixed, *active], definitions, threshold)
            if outcome["failed"]:
                raise RuntimeError(f"Context compaction failed: {outcome['error']}")
            active = view()
        if estimator.estimate([*fixed, *active], definitions) > limit:
            raise RuntimeError("Context exceeds this model's input budget and has no safe compressible history; reduce input or increase Context size")
        # Only the provider request is changed. The graph and result retain native canonical history.
        # Match the native pipeline after changing a provider-only view. This
        # pure helper repairs interrupted calls without changing canonical data.
        active = _clean_message_history(active, repair_last_response=True)
        active = request_context.model.prepare_messages(active, request_context.model_request_parameters)
        return await handler(replace(request_context, messages=active))
