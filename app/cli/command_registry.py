"""Slash command registry with completion engine."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class CommandDefinition:
    """Definition of a slash command."""

    name: str
    description: str = ""
    usage: str = ""
    aliases: list[str] = field(default_factory=list)
    arguments: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.usage:
            self.usage = f"/{self.name}"
            if self.arguments:
                for a in self.arguments:
                    label = a.get("label", "arg")
                    self.usage += f" <{label}>"


def loadRuntimeCommands() -> list[CommandDefinition]:
    """Build command definitions from runtime capabilities."""
    return [
        CommandDefinition(
            name="session new",
            description="Create a new session",
            usage="/session new <title>",
            arguments=[{"label": "title", "type": "string"}],
        ),
        CommandDefinition(
            name="session list",
            description="List all sessions",
            usage="/session list",
        ),
        CommandDefinition(
            name="session switch",
            description="Switch to a session",
            usage="/session switch <id>",
            arguments=[{"label": "id", "type": "session"}],
        ),
        CommandDefinition(
            name="session delete",
            description="Delete a session",
            usage="/session delete <id>",
            arguments=[{"label": "id", "type": "session"}],
        ),
        CommandDefinition(
            name="memory list",
            description="List all memories",
            usage="/memory list",
        ),
        CommandDefinition(
            name="memory add",
            description="Add a memory",
            usage="/memory add <content>",
            arguments=[{"label": "content", "type": "string"}],
        ),
        CommandDefinition(
            name="memory delete",
            description="Delete a memory",
            usage="/memory delete <id>",
            arguments=[{"label": "id", "type": "string"}],
        ),
        CommandDefinition(
            name="skill list",
            description="List all skills",
            usage="/skill list",
        ),
        CommandDefinition(
            name="skill show",
            description="Show skill details",
            usage="/skill show <name>",
            arguments=[{"label": "name", "type": "skill"}],
        ),
        CommandDefinition(
            name="skill reload",
            description="Rescan skills/ directory",
            usage="/skill reload",
        ),
        CommandDefinition(
            name="skill",
            description="Run a skill",
            usage="/skill <name> <task>",
            arguments=[{"label": "name", "type": "skill"}, {"label": "task", "type": "string"}],
        ),
        CommandDefinition(
            name="schedule list",
            description="List scheduled tasks (alias: /scheduler list)",
            usage="/schedule list",
        ),
        CommandDefinition(
            name="schedule create",
            description="Create a scheduled task (alias: /scheduler add)",
            usage="/schedule create <name> <cron> <prompt>",
            arguments=[
                {"label": "name", "type": "string"},
                {"label": "cron", "type": "string"},
                {"label": "prompt", "type": "string"},
            ],
        ),
        CommandDefinition(
            name="schedule delete",
            description="Delete a scheduled task (alias: /scheduler remove)",
            usage="/schedule delete <id>",
            arguments=[{"label": "id", "type": "string"}],
        ),
        CommandDefinition(
            name="schedule trigger",
            description="Trigger a scheduled task",
            usage="/schedule trigger <id>",
            arguments=[{"label": "id", "type": "string"}],
        ),
        CommandDefinition(
            name="workspace",
            description="Show workspace info",
            usage="/workspace",
        ),
        CommandDefinition(
            name="approval list",
            description="List pending approvals",
            usage="/approval list",
        ),
        CommandDefinition(
            name="approval approve",
            description="Approve a pending request",
            usage="/approval approve <id>",
            arguments=[{"label": "id", "type": "string"}],
        ),
        CommandDefinition(
            name="approval reject",
            description="Reject a pending request",
            usage="/approval reject <id>",
            arguments=[{"label": "id", "type": "string"}],
        ),
        CommandDefinition(
            name="tools",
            description="List available tools",
            usage="/tools",
        ),
        CommandDefinition(
            name="help",
            description="Show this help message",
            usage="/help",
        ),
        CommandDefinition(
            name="clear",
            description="Clear conversation",
            usage="/clear",
        ),
        CommandDefinition(
            name="exit",
            description="Exit the application",
            usage="/exit",
        ),
    ]


class CompletionEngine:
    """Fuzzy-matching command completion engine."""

    def __init__(self, commands: list[CommandDefinition]) -> None:
        self._commands = commands

    def fuzzyMatch(self, prefix: str, max_results: int = 10) -> list[CommandDefinition]:
        """Find commands matching prefix (fuzzy)."""
        if not prefix:
            return self._commands[:max_results]
        prefix = prefix.lower()
        scored: list[tuple[int, CommandDefinition]] = []
        for cmd in self._commands:
            full = f"/{cmd.name}"
            score = self._score(full, prefix)
            if score > 0:
                scored.append((score, cmd))
        scored.sort(key=lambda x: -x[0])
        return [c for _, c in scored[:max_results]]

    def _score(self, text: str, prefix: str) -> int:
        """Score how well prefix matches text (higher = better)."""
        text = text.lower()
        if text == prefix:
            return 1000
        if text.startswith(prefix):
            return 500 + len(prefix)
        idx = 0
        for ch in prefix:
            pos = text.find(ch, idx)
            if pos == -1:
                return 0
            idx = pos + 1
        return max(1, 100 - (idx - len(prefix)))
