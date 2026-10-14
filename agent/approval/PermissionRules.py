"""Permission configuration and rules, independent of interaction lifecycle."""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
from threading import RLock
from typing import Any
from agent.approval.PermissionsConfig import (PermissionsConfig, Rule, PERMISSIONS_PATH,
    SCOPE_PERSISTENT, SCOPE_SESSION, VALID_MODES, VALID_SCOPES, savePermissionsConfig)

class PermissionRules:
    def __init__(self, config: PermissionsConfig, config_path: Path = PERMISSIONS_PATH) -> None:
        self.config = config
        self.session_allow: list[Rule] = []
        self.session_deny: list[Rule] = []
        self._path = config_path
        self._lock = RLock()

    def setPermissionMode(self, mode: str) -> None:
        if mode not in VALID_MODES:
            raise ValueError(f"Invalid permission mode: {mode}")
        self.config.mode = mode

    def addRule(self, kind: str, tool: str, pattern: str, scope: str = SCOPE_PERSISTENT) -> Rule:
        if kind not in {"allow", "deny"} or scope not in VALID_SCOPES or not tool.strip() or not pattern:
            raise ValueError("Invalid permission rule")
        rule = Rule(tool=tool.strip(), pattern=pattern, scope=scope)
        with self._lock:
            if scope == SCOPE_PERSISTENT:
                candidate = deepcopy(self.config)
                getattr(candidate, kind).append(rule)
                savePermissionsConfig(candidate, self._path)
                getattr(self.config, kind).append(rule)
            else:
                (self.session_allow if kind == "allow" else self.session_deny).append(rule)
        return rule

    def permissionsSnapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"mode": self.config.mode, "valid_modes": list(VALID_MODES),
                    "timeout_seconds": self.config.timeout_seconds,
                    "allow": [r.toDict() for r in self.config.allow + self.session_allow],
                    "deny": [r.toDict() for r in self.config.deny + self.session_deny]}
