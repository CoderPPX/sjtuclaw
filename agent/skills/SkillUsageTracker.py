from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


USAGE_DIR = Path("data/skill_usage")


class SkillUsageRecord:
    """Tracks when and how a skill was used."""

    def __init__(
        self,
        skill_name: str,
        session_id: str,
        source: str,  # "explicit" or "auto"
        user_task: str,
        reason: str = "",
        output_path: str = "",
    ) -> None:
        self.skill_name = skill_name
        self.session_id = session_id
        self.source = source
        self.user_task = user_task
        self.reason = reason
        self.output_path = output_path
        self.created_at = datetime.now(timezone.utc).isoformat()


class SkillUsageTracker:
    """Records skill usage to disk for analytics."""

    def __init__(self) -> None:
        USAGE_DIR.mkdir(parents=True, exist_ok=True)

    def record(self, record: SkillUsageRecord, session: Any = None) -> None:
        payload = {
            "skill_name": record.skill_name,
            "session_id": record.session_id,
            "source": record.source,
            "user_task": record.user_task,
            "reason": record.reason,
            "output_path": record.output_path,
            "created_at": record.created_at,
        }
        if session is not None and hasattr(session, "addSkillUsageRecord"):
            session.addSkillUsageRecord(payload)
        path = USAGE_DIR / f"{record.session_id}.jsonl"
        with open(path, "a") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def listForSession(self, session_id: str) -> list[dict[str, Any]]:
        path = USAGE_DIR / f"{session_id}.jsonl"
        if not path.exists():
            return []
        records = []
        for line in path.read_text().splitlines():
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return records

    def deleteForSession(self, session_id: str) -> None:
        """Remove a session's skill-usage log."""
        path = USAGE_DIR / f"{session_id}.jsonl"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
