"""Unified Slash Command framework (Runtime-owned).

Public API:
  - CommandRegistry: register/list/search/complete/dispatch
  - SlashCommand, CommandParam: command definitions
  - Intents (CreateSessionIntent, ...): what dispatch emits for a frontend
  - CommandOutcome, CompletionResult: dispatch/complete results
  - PathCompleter (+ DirectoryLister protocol): workspace path completion
  - buildSessionCommands: the /session family

See doc/api-reference-commands.md and the plan at
plans/slash-command-framework.md.
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import (
    CommandInfo, CommandIntent, CommandOutcome, CommandParam, Completion,
    CompletionResult, CreateSessionIntent, DeleteSessionIntent, ListSessionsIntent,
    ParsedCommand, RenameSessionIntent, SwitchSessionIntent,
)
from app.runtime.commands.CommandParser import tokenize
from app.runtime.commands.CommandRegistry import CommandRegistry
from app.runtime.commands.Completer import PathCompleter
from app.runtime.commands.DirectoryLister import DirectoryLister
from app.runtime.commands.FuzzyMatcher import fuzzyMatch
from app.runtime.commands.SessionCommands import buildSessionCommands
from app.runtime.commands.SlashCommand import SlashCommand

__all__ = [
    "CommandRegistry", "SlashCommand", "CommandParam", "CommandInfo",
    "CommandIntent", "CommandOutcome", "Completion", "CompletionResult",
    "ParsedCommand", "CreateSessionIntent", "ListSessionsIntent",
    "SwitchSessionIntent", "RenameSessionIntent", "DeleteSessionIntent",
    "PathCompleter", "DirectoryLister", "fuzzyMatch", "tokenize",
    "buildSessionCommands",
]
