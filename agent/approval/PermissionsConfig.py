"""Permissions config for the approval system (Phase 2).

`config/permissions.json` is OPTIONAL: if absent, defaults are used
(mode=ask, no allow/deny rules, timeout 300s). If present but malformed, a
clear `PermissionsConfigError` is raised - no silent defaults (CLAUDE.md
config discipline applies to a file that exists, just not to a missing one,
since this is an enhancement config not mandated by any Step).

Loaded once at runtime build (app/runtime/__init__.py) and passed to
PermissionRules. Persistent rule additions (POST /approvals/rules with
scope=persistent) are written back through savePermissionsConfig().
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.persistence import atomicWriteJson, readJsonFile


PERMISSIONS_PATH = Path("config/permissions.json")

# Permission modes (Claude default/acceptEdits/plan/bypassPermissions;
# Codex suggest/auto-edit/full-auto).
MODE_ASK = "ask"                  # prompt for every write/shell (default)
MODE_ACCEPT_EDITS = "accept_edits"  # auto-approve write; still prompt shell
MODE_PLAN = "plan"                # auto-reject all write/shell (read-only)
MODE_FULL = "full"                # auto-approve all (dangerous, no sandbox)
VALID_MODES = (MODE_ASK, MODE_ACCEPT_EDITS, MODE_PLAN, MODE_FULL)

SCOPE_PERSISTENT = "persistent"   # saved to config/permissions.json
SCOPE_SESSION = "session"         # in-memory only, cleared on restart
VALID_SCOPES = (SCOPE_PERSISTENT, SCOPE_SESSION)


class PermissionsConfigError(Exception):
    pass


@dataclass
class Rule:
    """An allow/deny rule: glob `pattern` matched against the tool's signature.

    The signature per tool (see PermissionPolicy._signature):
      run_command                       -> the command text
      create_file/overwrite_file/edit_file -> the path
      copy_attachment_to_workspace      -> target_path
      new_shell                         -> the cwd (or "")
      select_skill                      -> the skill_name
    """

    tool: str
    pattern: str
    scope: str = SCOPE_PERSISTENT

    def toDict(self) -> dict[str, Any]:
        return {"tool": self.tool, "pattern": self.pattern, "scope": self.scope}

    @classmethod
    def fromDict(cls, data: dict[str, Any]) -> "Rule":
        return cls(
            tool=str(data.get("tool", "")),
            pattern=str(data.get("pattern", "")),
            scope=str(data.get("scope", SCOPE_PERSISTENT)),
        )


@dataclass
class PermissionsConfig:
    mode: str = MODE_ASK
    allow: list[Rule] = field(default_factory=list)
    deny: list[Rule] = field(default_factory=list)
    timeout_seconds: int = 300

    def toDict(self) -> dict[str, Any]:
        # Only persistent rules are written back; session rules are in-memory.
        return {
            "mode": self.mode,
            "allow": [r.toDict() for r in self.allow if r.scope == SCOPE_PERSISTENT],
            "deny": [r.toDict() for r in self.deny if r.scope == SCOPE_PERSISTENT],
            "timeout_seconds": self.timeout_seconds,
        }


def _parseRules(raw: Any, kind: str, path: Path) -> list[Rule]:
    if not isinstance(raw, list):
        raise PermissionsConfigError(f"permissions.json ({path}): '{kind}' must be a list")
    rules: list[Rule] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise PermissionsConfigError(
                f"permissions.json ({path}): '{kind}[{i}]' must be an object")
        tool = str(item.get("tool", ""))
        pattern = str(item.get("pattern", ""))
        scope = str(item.get("scope", SCOPE_PERSISTENT))
        if not tool or not pattern:
            raise PermissionsConfigError(
                f"permissions.json ({path}): '{kind}[{i}]' requires non-empty 'tool' and 'pattern'")
        if scope not in VALID_SCOPES:
            raise PermissionsConfigError(
                f"permissions.json ({path}): '{kind}[{i}]' invalid scope '{scope}' "
                f"(valid: {', '.join(VALID_SCOPES)})")
        rules.append(Rule(tool=tool, pattern=pattern, scope=scope))
    return rules


def loadPermissionsConfig(path: Path = PERMISSIONS_PATH) -> PermissionsConfig:
    """Load permissions config.

    Missing file -> defaults (no error; this config is optional).
    Present but malformed -> raise PermissionsConfigError.
    """
    if not path.exists():
        return PermissionsConfig()
    try:
        data = readJsonFile(path)
    except json.JSONDecodeError as e:
        raise PermissionsConfigError(f"Invalid permissions config ({path}): {e}")
    if not isinstance(data, dict):
        raise PermissionsConfigError(f"permissions.json ({path}): top level must be a JSON object")

    mode = str(data.get("mode", MODE_ASK))
    if mode not in VALID_MODES:
        raise PermissionsConfigError(
            f"permissions.json ({path}): invalid mode '{mode}' "
            f"(valid: {', '.join(VALID_MODES)})")
    timeout = data.get("timeout_seconds", 300)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 0:
        raise PermissionsConfigError(
            f"permissions.json ({path}): timeout_seconds must be a non-negative int, got {timeout!r}")
    allow = _parseRules(data.get("allow", []), "allow", path)
    deny = _parseRules(data.get("deny", []), "deny", path)
    return PermissionsConfig(mode=mode, allow=allow, deny=deny, timeout_seconds=timeout)


def savePermissionsConfig(cfg: PermissionsConfig, path: Path = PERMISSIONS_PATH) -> None:
    """Write mode + persistent rules back to config (session rules are not
    persisted). Raises OSError on write failure (surfaced to the caller)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    atomicWriteJson(path, cfg.toDict())
