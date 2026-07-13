"""Minimal SJTUClaw CLI REPL.

A thin presentation layer over the Runtime (README §8.6): the CLI can set a
workspace and approve tool executions inline. Approval prompts are issued by
ApprovalManager via input() (interactive mode); the runtime blocks on the
user's decision before running write/shell tools (README §8.5) and before
loading an autonomously-selected skill (README §9.4).

This is intentionally minimal (stdlib only). The full Textual TUI described in
prompts/cli.md is a separate, larger task.
"""

from __future__ import annotations

import argparse
import sys

from app.runtime import (
    buildRuntime, getRuntime, getSessionManager, getWorkspaceManager,
)


def _out(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def _newSession(session_manager, workspace_manager, workspace: str, title: str):
    """Create a session bound to workspace and return its id."""
    session = session_manager.new(workspace_path=workspace, title=title)
    workspace_manager.ensureBound(session.session_id, workspace)
    return session.session_id


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="sjtuclaw-cli",
        description="SJTUClaw CLI - interactive REPL (approves tools inline).",
    )
    parser.add_argument(
        "--workspace", "-w", default=None,
        help="Workspace path (absolute or relative). If omitted, prompted at startup.",
    )
    parser.add_argument(
        "--name", default="CLI Session",
        help="Session title (default: 'CLI Session').",
    )
    args = parser.parse_args()

    # A workspace is required to create a session (SessionManager.new enforces
    # an existing directory). If not supplied, ask for it.
    workspace = args.workspace
    if not workspace:
        try:
            workspace = input("Workspace path: ").strip()
        except (EOFError, KeyboardInterrupt):
            _out("\nNo workspace given. Exiting.\n")
            return 1
        if not workspace:
            _out("No workspace given. Exiting.\n")
            return 1

    buildRuntime(interactive=True)
    runtime = getRuntime()
    session_manager = getSessionManager()
    workspace_manager = getWorkspaceManager()

    try:
        session_id = _newSession(session_manager, workspace_manager, workspace, args.name)
    except ValueError as exc:
        _out(f"Could not start session: {exc}\n")
        return 1

    _out(f"SJTUClaw CLI ready.\n")
    _out(f"  session   = {session_id[:8]}\n")
    _out(f"  workspace = {workspace}\n")
    _out("Commands: /workspace <path>  /new  /exit\n")

    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            _out("\nBye.\n")
            return 0
        if not line:
            continue
        if line in ("/exit", "/quit", "exit", "quit"):
            _out("Bye.\n")
            return 0
        if line == "/new":
            try:
                session_id = _newSession(session_manager, workspace_manager, workspace, args.name)
            except ValueError as exc:
                _out(f"Could not start session: {exc}\n")
                continue
            _out(f"New session: {session_id[:8]}\n")
            continue
        if line.startswith("/workspace"):
            parts = line.split(maxsplit=1)
            if len(parts) < 2:
                _out("Usage: /workspace <path>\n")
                continue
            new_ws = parts[1].strip()
            try:
                session_id = _newSession(session_manager, workspace_manager, new_ws, args.name)
                workspace = new_ws
            except ValueError as exc:
                _out(f"Could not switch workspace: {exc}\n")
                continue
            _out(f"Workspace set to: {new_ws} (new session {session_id[:8]})\n")
            continue
        # Chat turn: runtime.run() blocks on any approval prompt inline.
        try:
            reply = runtime.run(session_id, line)
        except Exception as exc:  # surface runtime/LLM errors without dying
            _out(f"[error] {exc}\n")
            continue
        _out(reply + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
