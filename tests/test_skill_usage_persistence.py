import tempfile
import unittest
from pathlib import Path

from agent.sessions.Session import Session
from agent.sessions.SessionStore import SessionStore
import agent.skills.SkillUsageTracker as usage_module
from agent.skills.SkillUsageTracker import SkillUsageRecord, SkillUsageTracker


class SkillUsagePersistenceTest(unittest.TestCase):
    def test_record_is_embedded_in_session_json(self):
        root = Path(tempfile.mkdtemp())
        original_usage_dir = usage_module.USAGE_DIR
        usage_module.USAGE_DIR = root / "usage"
        try:
            session = Session(session_id="s1", workspace_path=str(root))
            tracker = SkillUsageTracker()
            tracker.record(SkillUsageRecord(
                skill_name="course-report", session_id="s1", source="explicit",
                user_task="write a report", output_path="report.md",
            ), session=session)
            store = SessionStore(root / "sessions")
            store.save(session)
            loaded = store.load("s1")
            self.assertEqual(loaded.skill_usage_records[0]["skill_name"], "course-report")
            self.assertEqual(loaded.skill_usage_records[0]["output_path"], "report.md")
        finally:
            usage_module.USAGE_DIR = original_usage_dir
            import shutil
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
