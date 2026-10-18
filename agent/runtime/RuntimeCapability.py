"""Native request views and tool-result policy; canonical messages remain intact."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai._agent_graph import _clean_message_history
from pydantic_ai import ToolFailed, ModelRetry
from pydantic_ai.messages import ModelRequest, SystemPromptPart
from agent.runtime.ToolResultPolicy import normalizeResult
from agent.context.TokenEstimator import TokenEstimator
from agent.providers.ModelConfig import DEFAULT_MAX_OUTPUT_TOKENS


class RuntimeCapability(AbstractCapability):
    def __init__(self, owner: Any, manager: Any, config: Any, emit: Any, repository: Any = None) -> None:
        self.repository = repository
        self.owner, self.manager, self.config, self.emit = owner, manager, config, emit
        self.prefix = list(owner.history[:owner.compacted_up_to])
        self.messages: list[Any] = []

    def capture(self, messages: list[Any]) -> None:
        self.messages = list(messages)
        self.owner.history = [*self.prefix, *messages]

    async def before_tool_execute(self, ctx: Any, *, call: Any, tool_def: Any, args: Any) -> Any:
        if self.repository is not None:
            current = await self.repository.get(self.owner.owner_type, self.owner.owner_id)
            if current is None:
                raise RuntimeError("Conversation was removed while execution was pending")
            self.owner.approval_mode = current.approval_mode
        return args

    async def wrap_tool_execute(self, ctx: Any, *, call: Any, tool_def: Any, args: Any, handler: Any) -> Any:
        try:
            return await handler(args)
        except (ToolFailed, ModelRetry) as error:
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
