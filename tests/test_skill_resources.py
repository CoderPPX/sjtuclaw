"""Skill resource/script framework tests (ported from finance).

Uses an isolated temp skills/ root with a fixture skill that bundles a
reference, a script, a binary asset, and agents/openai.yaml metadata.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.skills.SkillLoader import SkillLoadError, SkillLoader  # noqa: E402
from agent.skills.SkillRegistry import SkillRegistry  # noqa: E402
from agent.tools.SkillResourceTools import (  # noqa: E402
    ReadSkillResourceTool, RunSkillScriptTool,
)
from agent.tools.ToolCall import ToolCall  # noqa: E402
from gateway.SkillRouter import createSkillRouter  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

SKILL_MD = """---
name: demo-skill
description: A fixture skill for tests
compatibility: ">=1.0"
---

# Demo Skill

Use the bundled reference and script.
"""

OPENAI_YAML = """\
interface:
  display_name: "Demo Skill"
  short_description: "fixture demo"
  default_prompt: "Run the demo"
"""

GUIDE_MD = "# Guide\nThis is a text reference."

ECHO_PY = (
    "import sys\n"
    "print('args:', ' '.join(sys.argv[1:]))\n"
)


def _makeFixtureSkillsRoot(tmp: str) -> Path:
    root = Path(tmp) / "skills"
    sk = root / "demo-skill"
    (sk / "references").mkdir(parents=True)
    (sk / "scripts").mkdir(parents=True)
    (sk / "assets").mkdir(parents=True)
    (sk / "agents").mkdir(parents=True)
    (sk / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    (sk / "agents" / "openai.yaml").write_text(OPENAI_YAML, encoding="utf-8")
    (sk / "references" / "guide.md").write_text(GUIDE_MD, encoding="utf-8")
    (sk / "scripts" / "echo_args.py").write_text(ECHO_PY, encoding="utf-8")
    (sk / "assets" / "data.bin").write_bytes(b"\x00\x01\x02\x03bin")
    return root


class SkillLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        self.root = _makeFixtureSkillsRoot(self._tmp)
        self.loader = SkillLoader(skills_root=self.root)

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_load_metadata_reads_openai_yaml(self):
        skill = self.loader.loadMetadata("demo-skill")
        self.assertEqual(skill.display_name, "Demo Skill")
        self.assertEqual(skill.short_description, "fixture demo")
        self.assertEqual(skill.default_prompt, "Run the demo")
        self.assertEqual(skill.compatibility, ">=1.0")

    def test_load_scans_resource_subdirs(self):
        skill = self.loader.load("demo-skill")
        self.assertIn("references/guide.md", skill.references)
        self.assertIn("scripts/echo_args.py", skill.scripts)
        self.assertIn("assets/data.bin", skill.assets)
        self.assertIn("references/guide.md", skill.resources)
        self.assertIn("scripts/echo_args.py", skill.resources)

    def test_resolve_resource_text(self):
        path = self.loader.resolveResource("demo-skill", "references/guide.md")
        self.assertTrue(path.is_file())
        self.assertIn("Guide", path.read_text(encoding="utf-8"))

    def test_resolve_resource_rejects_traversal(self):
        with self.assertRaises(SkillLoadError):
            self.loader.resolveResource("demo-skill", "../etc/passwd")
        with self.assertRaises(SkillLoadError):
            self.loader.resolveResource("demo-skill", "/etc/passwd")

    def test_resolve_resource_rejects_unlisted(self):
        with self.assertRaises(SkillLoadError):
            self.loader.resolveResource("demo-skill", "references/missing.md")

    def test_resolve_resource_kind_scripts(self):
        path = self.loader.resolveResource("demo-skill", "scripts/echo_args.py", kind="scripts")
        self.assertTrue(path.is_file())

    def test_skill_directory_invalid_name(self):
        with self.assertRaises(SkillLoadError):
            self.loader.skillDirectory("../etc")

    def test_name_must_match_directory(self):
        bad = self.root / "mismatch"
        bad.mkdir()
        (bad / "SKILL.md").write_text("---\nname: other\n---\nbody", encoding="utf-8")
        with self.assertRaises(SkillLoadError):
            self.loader.load("mismatch")


class SkillResourceToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        root = _makeFixtureSkillsRoot(self._tmp)
        self.registry = SkillRegistry(SkillLoader(skills_root=root))
        self.reader = ReadSkillResourceTool(self.registry)
        self.runner = RunSkillScriptTool(self.registry)

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _call(self, tool, args):
        return tool.execute(ToolCall(
            tool_call_id="t1", tool_name=tool.definition.name, arguments=args,
        ))

    def test_read_text_resource(self):
        r = self._call(self.reader, {"skill_name": "demo-skill", "resource_path": "references/guide.md"})
        self.assertFalse(r.is_error)
        self.assertIn("Guide", r.result)
        self.assertIn("mime_type", r.result)

    def test_read_binary_resource_metadata_only(self):
        r = self._call(self.reader, {"skill_name": "demo-skill", "resource_path": "assets/data.bin"})
        self.assertFalse(r.is_error)
        payload = json.loads(r.result)
        self.assertTrue(payload["binary"])
        self.assertNotIn("This is a text reference", r.result)

    def test_read_missing_resource(self):
        r = self._call(self.reader, {"skill_name": "demo-skill", "resource_path": "references/missing.md"})
        self.assertTrue(r.is_error)

    def test_run_script_returns_stdout(self):
        r = self._call(self.runner, {
            "skill_name": "demo-skill",
            "script_path": "scripts/echo_args.py",
            "args": ["hello", "world"],
        })
        self.assertFalse(r.is_error)
        payload = json.loads(r.result)
        self.assertEqual(payload["exit_code"], 0)
        self.assertIn("hello world", payload["stdout"])

    def test_run_script_unsupported_type(self):
        # Add a .txt "script" the loader will list but runner can't execute.
        sk = self.registry.skillDirectory("demo-skill")
        (sk / "scripts" / "notes.txt").write_text("not executable", encoding="utf-8")
        # invalidate the registry cache so the new file is discovered
        self.registry._loaded.pop("demo-skill", None)
        r = self._call(self.runner, {
            "skill_name": "demo-skill",
            "script_path": "scripts/notes.txt",
            "args": [],
        })
        self.assertTrue(r.is_error)

    def test_run_script_args_validation(self):
        r = self._call(self.runner, {
            "skill_name": "demo-skill",
            "script_path": "scripts/echo_args.py",
            "args": "not-a-list",
        })
        self.assertTrue(r.is_error)


class SkillRouterTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp()
        root = _makeFixtureSkillsRoot(self._tmp)
        self.registry = SkillRegistry(SkillLoader(skills_root=root))

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_list_skills_returns_index(self):
        app = FastAPI()
        app.include_router(createSkillRouter(self.registry))
        client = TestClient(app)
        r = client.get("/skills")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        names = [s["name"] for s in data]
        self.assertIn("demo-skill", names)
        demo = [s for s in data if s["name"] == "demo-skill"][0]
        self.assertEqual(demo["display_name"], "Demo Skill")
        self.assertEqual(demo["short_description"], "fixture demo")


if __name__ == "__main__":
    unittest.main()
