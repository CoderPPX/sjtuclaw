"""Tests for the read-only Shuiyuan deep-search skill."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.skills.SkillLoader import SkillLoader  # noqa: E402
from agent.skills.SkillRegistry import SkillRegistry  # noqa: E402


class ShuiyuanDeepSearchSkillTest(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = SkillRegistry(SkillLoader(_PROJECT_ROOT / "skills"))

    def test_skill_is_discoverable_with_ui_metadata(self) -> None:
        skill = self.registry.get("shuiyuan-deepsearch")
        self.assertIsNotNone(skill)
        assert skill is not None
        self.assertEqual(skill.display_name, "Shuiyuan Deep Search")
        self.assertIn("深度调研", skill.description)

    def test_skill_is_read_only_and_bounded(self) -> None:
        skill = self.registry.get("shuiyuan-deepsearch")
        assert skill is not None
        context = skill.toContextBlock()
        self.assertIn("只读研究流程", context)
        self.assertIn("最多 2 轮检索", context)
        self.assertIn("禁止调用 `create_shuiyuan_topic`", context)
        self.assertIn("references/research-checklist.md", skill.references)
        self.assertEqual(skill.workflow_id, "shuiyuan_deepsearch")
        self.assertEqual(skill.requires_integrations, ["shuiyuan"])
        self.assertEqual(skill.requires_capabilities, ["shuiyuan.read"])
        self.assertIn("shuiyuan:references/rules.md", skill.optional_resources)


if __name__ == "__main__":
    unittest.main()
