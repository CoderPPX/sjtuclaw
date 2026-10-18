"""Read-only review of old glob rules and numeric weekday tasks; never migrate data."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def auditSettings(permissions: Path, tasks: Path) -> dict[str, Any]:
    """Return review locations without exposing commands, prompts or credentials."""
    result: dict[str, Any] = {"rules_to_review": [], "numeric_weekday_tasks": [], "errors": []}
    if permissions.is_file():
        try:
            config = json.loads(permissions.read_text(encoding="utf-8"))
            for kind in ("allow", "deny"):
                for index, rule in enumerate(config.get(kind, [])):
                    if any(char in rule.get("pattern", "") for char in "*?["):
                        result["rules_to_review"].append({"kind": kind, "index": index, "tool": rule.get("tool"), "file": str(permissions)})
        except (OSError, ValueError, TypeError, AttributeError):
            result["errors"].append(str(permissions))
    for path in sorted(tasks.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            fields = str(data.get("cron_expression") or "").split()
            if len(fields) == 5 and any(char.isdigit() for char in fields[4]):
                result["numeric_weekday_tasks"].append({"file": str(path), "task_id": data.get("task_id"), "weekday": fields[4], "numeric_base": "Monday=0"})
        except (OSError, ValueError, TypeError, AttributeError):
            result["errors"].append(str(path))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--permissions", type=Path, default=Path("config/permissions.json"))
    parser.add_argument("--tasks", type=Path, default=Path("data/tasks"))
    args = parser.parse_args()
    print(json.dumps(auditSettings(args.permissions, args.tasks), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
