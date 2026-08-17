"""SJTUClaw Textual CLI entry point. Run with ``python -m app.cli``.

Builds the Runtime (interactive=False, so approvals arrive as events the TUI
renders rather than blocking on input()) and launches the Textual app without
creating or selecting a session. The user explicitly switches or creates one.
"""

from __future__ import annotations

import argparse
import os

from app.runtime import (
    buildRuntime, getApprovalManager, getAskManager, getChatManager,
    getCommandRegistry, getMemoryStore, getModelName,
    getPydanticRunner, getInteractionBroker,
    getSchedulerManager, getSessionManager, getSkillRegistry,
    getWorkspaceManager,
)
from app.runtime.commands.IntentExecutor import IntentExecutor
from app.cli.App import SjtuclawApp


def buildBundle() -> dict:
    sm = getSessionManager()
    am = getApprovalManager()
    return {
        "pydantic_runner": getPydanticRunner(),
        "interaction_broker": getInteractionBroker(),
        "session_manager": sm,
        "approval_manager": am,
        "ask_manager": getAskManager(),
        "command_registry": getCommandRegistry(),
        "intent_executor": IntentExecutor(sm, getChatManager(), approval_manager=am),
        "scheduler_manager": getSchedulerManager(),
        "memory_store": getMemoryStore(),
        "skill_registry": getSkillRegistry(),
        "workspace_manager": getWorkspaceManager(),
        "model_name": getModelName(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="sjtuclaw-cli",
        description="SJTUClaw Textual CLI - chat, slash commands, approvals.",
    )
    parser.add_argument(
        "--workspace", "-w", default=None,
        help="Default workspace for a manually created session (does not create one).",
    )
    parser.add_argument(
        "--name",
        default="CLI",
        help="Default title for a manually created session.",
    )
    args = parser.parse_args()

    workspace = args.workspace or os.getcwd()

    buildRuntime(interactive=False)
    app = SjtuclawApp(
        session_id="",
        workspace=workspace,
        runtime_bundle=buildBundle(),
        default_session_name=args.name,
    )
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
