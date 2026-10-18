"""Deferred user interaction tool for the PydanticAI runner."""

from __future__ import annotations

from pydantic_ai import CallDeferred, RunContext
from pydantic_ai.toolsets import FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps


def buildAsyncInteractionToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="interaction-async")

    @toolset.tool(sequential=True, metadata={'modes': ['chat', 'session']})
    def ask_user(
        _ctx: RunContext[PydanticRunDeps],
        question: str,
        options: list[str] | None = None,
        allow_chat: bool = True,
    ) -> str:
        """Ask the user a question and suspend this run until they answer."""
        del question, options, allow_chat
        raise CallDeferred

    return toolset
