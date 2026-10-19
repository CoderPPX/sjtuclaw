from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from threading import Event
from contextvars import ContextVar
from contextlib import contextmanager
from collections.abc import Iterator
from agent.shell.CommandExecutor import CommandExecutor, CommandExecutionOptions

from agent.conversations.Conversation import ConversationRecord
from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionPolicy import PermissionPolicy

_tool_permission: ContextVar[tuple[str, str, str, str] | None] = ContextVar("tool_permission", default=None)


@dataclass
class PydanticRunDeps:
    owner_id: str
    owner_type: str
    owner: ConversationRecord
    permission_policy: PermissionPolicy | None = None
    interaction_broker: InteractionBroker | None = None
    run_id: str = ""
    abort_event: Event = field(default_factory=Event)
    file_write_snapshots: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    event_sink: Callable[[Any], None] | None = None
    workspace_manager: Any = None
    command_executor: CommandExecutor | None = None
    command_options: CommandExecutionOptions | None = None
    attachment_service: Any = None
    download_registry: Any = None
    skill_registry: Any = None
    workflow_registry: Any = None
    workflow_run_store: Any = None
    canvas_client: Any = None
    auxiliary_llm: Any = None
    shuiyuan_client: Any = None
    jcourse_client: Any = None
    jwxt_client: Any = None
    icourse_client: Any = None
    mysjtu_browser: Any = None
    web_search_client: Any = None
    comfyui_client: Any = None


def approvalMode(deps: PydanticRunDeps) -> str:
    bound = _tool_permission.get()
    if bound is not None and bound[:3] == (
        getattr(deps, "run_id", ""), getattr(deps, "owner_type", ""), getattr(deps, "owner_id", "")
    ):
        return bound[3]
    return deps.owner.approval_mode


@contextmanager
def toolPermission(deps: PydanticRunDeps, mode: str) -> Iterator[None]:
    token = _tool_permission.set((deps.run_id, deps.owner_type, deps.owner_id, mode))
    try:
        yield
    finally:
        _tool_permission.reset(token)
