"""SJTUClaw Textual CLI entry point. Run with ``python -m app.cli``.

Builds the Runtime (interactive=False, so approvals arrive as events the TUI
renders rather than blocking on input()), creates a session bound to a
workspace, and launches the Textual app.
"""

from __future__ import annotations

import argparse
import os
import sys

from app.runtime import (
    buildRuntime, getApprovalManager, getCommandRegistry, getMemoryStore,
    getModelName, getRuntime, getSchedulerManager, getSessionManager,
    getSkillRegistry, getWorkspaceManager,
)
from app.runtime.commands.IntentExecutor import IntentExecutor
from app.cli.app import SjtuclawApp


def build_bundle() -> dict:
    sm = getSessionManager()
    am = getApprovalManager()
    return {
        "runtime": getRuntime(),
        "session_manager": sm,
        "approval_manager": am,
        "command_registry": getCommandRegistry(),
        "intent_executor": IntentExecutor(sm, approval_manager=am),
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
        help="Workspace path (default: current directory).",
    )
    parser.add_argument("--name", default="CLI", help="Session title.")
    args = parser.parse_args()

    workspace = args.workspace or os.getcwd()

    buildRuntime(interactive=False)
    sm = getSessionManager()
    wm = getWorkspaceManager()
    try:
        session = sm.new(workspace_path=workspace, title=args.name)
        wm.ensureBound(session.session_id, workspace)
    except ValueError as e:
        print(f"Cannot start session: {e}", file=sys.stderr)
        return 1

    app = SjtuclawApp(
        session_id=session.session_id, workspace=workspace,
        runtime_bundle=build_bundle(),
    )
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
