"""Risk hints for tool calls shown in the approval UI (Phase 3).

Returns a short warning string for potentially destructive commands/operations,
or "" if nothing notable. The runtime annotates ApprovalRequiredEvent with it
so the frontend can flag risk consistently - and so the logic is unit-testable
rather than buried in JS.

This is advisory only: it never blocks or auto-decides anything (that is the
job of the permission mode + deny rules). It just helps the user spot danger
in the approval card.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

import re
from typing import Any


def riskHint(tool_name: str, arguments: dict[str, Any]) -> str:
    """Return a non-empty risk warning for notable operations, else ""."""
    if tool_name == "run_command":
        return _commandRisk(str(arguments.get("command", "")))
    if tool_name == "write_file" and arguments.get("operation") == "overwrite":
        return LocalizedText('approval.risk.overwrite', "overwrites an existing file")
    return ""


def _commandRisk(cmd: str) -> str:
    if not cmd:
        return ""
    low = cmd.lower()
    # Recursive / forced delete (rm -r, rm -rf, rm -fr, rm with a glob).
    if re.search(r"\brm\b\s+-[a-z]*r", cmd, re.I) or re.search(r"\brm\b[^;|&]*\*", cmd, re.I):
        return LocalizedText('approval.risk.recursiveDelete', "recursive delete (rm -rf) - irreversible")
    # Elevated privileges.
    if re.search(r"(^|[;&|]\s*|\s)sudo\b", cmd):
        return LocalizedText('approval.risk.sudo', "runs with elevated privileges (sudo)")
    # Remote script piped to a shell.
    if re.search(r"\b(curl|wget)\b.*\|\s*(sh|bash)\b", low):
        return LocalizedText('approval.risk.remoteScript', "pipes a remote script into a shell")
    # Filesystem format / raw disk write.
    if re.search(r"\bmkfs\b", low):
        return LocalizedText('approval.risk.format', "formats a filesystem (mkfs)")
    if re.search(r"\bdd\b.*\bof=", low):
        return LocalizedText('approval.risk.diskWrite', "raw disk write (dd)")
    # Permission changes.
    if re.search(r"(^|[;&|]\s*|\s)chmod\b", cmd):
        return LocalizedText('approval.risk.permissions', "changes file permissions (chmod)")
    # Redirect to an absolute path (could clobber system files).
    if re.search(r">\s*/\S", cmd):
        return LocalizedText('approval.risk.redirect', "redirects output to an absolute path")
    return ""
