from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionPolicy import PermissionPolicy


@dataclass
class PydanticRunDeps:
    owner_id: str
    owner_type: str
    owner: Any
    permission_policy: PermissionPolicy | None = None
    interaction_broker: InteractionBroker | None = None
    run_id: str = ""
    event_sink: Callable[[Any], None] | None = None
    workspace_manager: Any = None
    shell_manager: Any = None
    attachment_service: Any = None
    document_parser: Any = None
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
