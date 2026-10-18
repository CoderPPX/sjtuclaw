"""Select native PydanticAI toolsets from one exposure policy.

Tool metadata owns mode visibility; a harness profile owns loading strategy.
This module neither dispatches calls nor replaces parameter validation/approval.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps
from agent.tools.AsyncAttachmentToolset import buildAsyncAttachmentToolset
from agent.tools.AsyncCanvasToolset import buildAsyncCanvasToolset
from agent.tools.AsyncComfyUIToolset import buildAsyncComfyUIToolset
from agent.tools.AsyncInteractionToolset import buildAsyncInteractionToolset
from agent.tools.AsyncShuiyuanToolset import buildAsyncShuiyuanToolset
from agent.tools.AsyncSjtuToolset import buildAsyncSjtuToolsets
from agent.tools.AsyncSkillToolset import buildAsyncSkillToolset
from agent.tools.AsyncWebSearchToolset import buildAsyncWebSearchToolset
from agent.tools.AsyncWorkflowToolset import buildAsyncWorkflowToolset
from agent.tools.AsyncWorkspaceToolset import buildAsyncWorkspaceToolset


class ToolExposureError(ValueError):
    pass


@dataclass(frozen=True)
class HarnessProfile:
    mode: Literal["chat", "session"]
    deferred: bool


CHAT_PROFILE = HarnessProfile(mode="chat", deferred=False)
SESSION_PROFILE = HarnessProfile(mode="session", deferred=True)


def harnessProfile(mode: str) -> HarnessProfile:
    if mode == "chat":
        return CHAT_PROFILE
    if mode == "session":
        return SESSION_PROFILE
    raise ToolExposureError(f"Unknown harness mode: {mode}")


def exposedToolNames(
    toolset: FunctionToolset[PydanticRunDeps],
    profile: HarnessProfile,
    restrictions: frozenset[str] | None = None,
) -> frozenset[str]:
    """Validate declarations and derive visibility, without executing tools."""
    names: set[str] = set()
    for name, tool in toolset.tools.items():
        metadata = tool.metadata or {}
        modes = metadata.get("modes")
        enabled = metadata.get("enabled", True)
        if (
            not isinstance(modes, (list, tuple, frozenset)) or not modes
            or any(not isinstance(mode, str) or mode not in {"chat", "session"} for mode in modes)
            or type(enabled) is not bool
        ):
            raise ToolExposureError(f"Tool '{name}' needs explicit valid exposure metadata")
        if tool.defer_loading:
            raise ToolExposureError(f"Tool '{name}' must leave loading strategy to its harness profile")
        if enabled and profile.mode in modes and (restrictions is None or name in restrictions):
            names.add(name)
    return frozenset(names)


def _enabledToolsets(deps: PydanticRunDeps) -> list[FunctionToolset[PydanticRunDeps]]:
    result: list[FunctionToolset[PydanticRunDeps]] = []
    # Dependency readiness is independent of mode visibility. Never gate
    # read_attachment on the current number of files: tools may create one.
    factories = (
        (deps.workspace_manager, buildAsyncWorkspaceToolset),
        (deps.skill_registry, buildAsyncSkillToolset),
        (deps.attachment_service, buildAsyncAttachmentToolset),
        (deps.interaction_broker, buildAsyncInteractionToolset),
        (deps.workflow_registry, buildAsyncWorkflowToolset),
        (deps.canvas_client, buildAsyncCanvasToolset),
        (deps.shuiyuan_client, buildAsyncShuiyuanToolset),
        (deps.web_search_client, buildAsyncWebSearchToolset),
        (deps.comfyui_client, buildAsyncComfyUIToolset),
    )
    for dependency, factory in factories:
        if dependency is not None:
            result.append(factory())
    result.extend(buildAsyncSjtuToolsets(
        jcourse_client=deps.jcourse_client,
        jwxt_client=deps.jwxt_client,
        icourse_client=deps.icourse_client,
        mysjtu_browser=deps.mysjtu_browser,
    ))
    return result


def buildHarnessToolsets(
    profile: HarnessProfile,
    deps: PydanticRunDeps,
    *,
    extra_toolsets: Sequence[FunctionToolset[PydanticRunDeps]] = (),
    mcp_toolsets: Sequence[AbstractToolset[PydanticRunDeps]] = (),
    restrictions: frozenset[str] | None = None,
) -> list[AbstractToolset[PydanticRunDeps]]:
    """Filter before indexing/revealing; restrictions can only narrow access."""
    if profile != harnessProfile(deps.owner_type):
        raise ToolExposureError("Harness profile does not match the conversation owner")
    if restrictions == frozenset():
        return []
    result: list[AbstractToolset[PydanticRunDeps]] = []
    seen: set[str] = set()
    for toolset in [*_enabledToolsets(deps), *extra_toolsets]:
        if not isinstance(toolset, FunctionToolset):
            raise ToolExposureError("Extra native toolsets must declare function exposure; use the MCP group for external tools")
        names = exposedToolNames(toolset, profile, restrictions)
        duplicate = seen & names
        if duplicate:
            raise ToolExposureError("Duplicate exposed tool names: " + ", ".join(sorted(duplicate)))
        seen.update(names)
        if not names:
            continue
        visible = toolset.filtered(lambda _ctx, definition, allowed=names: definition.name in allowed)
        result.append(visible.defer_loading() if profile.deferred else visible)
    # External metadata is never an authority to enable MCP in Chat. Filter
    # the final (prefixed) names before putting them in the deferred index.
    if profile.mode == "session":
        for toolset in mcp_toolsets:
            visible = toolset.filtered(lambda _ctx, definition: restrictions is None or definition.name in restrictions)
            result.append(visible.defer_loading())
    return result
