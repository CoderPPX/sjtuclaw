"""Only synthetic data: tool contracts, projections, and native SQLite history."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from pydantic_ai import ToolFailed
from pydantic_ai.messages import ModelRequest, SystemPromptPart, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from agent.conversations.Conversation import ConversationRecord
from agent.conversations.ConversationRepository import ConversationRepository
from agent.runtime.ConversationRunner import PydanticConversationRunner
from agent.runtime.RunDeps import PydanticRunDeps
from agent.runtime.ToolResultPolicy import normalizeResult
from agent.tools.AsyncJwxtToolset import buildAsyncJwxtToolset


class JwxtToolsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.client = Mock()
        self.ctx = SimpleNamespace(deps=PydanticRunDeps(
            owner_id="synthetic", owner_type="chat", owner=None, jwxt_client=self.client))
        self.tools = buildAsyncJwxtToolset().tools

    async def test_public_schema_has_unambiguous_term_names(self) -> None:
        self.assertEqual(set(self.tools), {"get_course_grades", "get_class_schedule"})
        for tool in self.tools.values():
            schema = tool.function_schema.json_schema
            self.assertEqual(set(schema["properties"]), {"academic_year", "semester"})
            self.assertEqual(schema["properties"]["semester"]["enum"], ["fall", "spring", "summer"])
            for semester, code in (("fall", 3), ("spring", 12), ("summer", 16)):
                self.client.getGrades.return_value = []
                self.client.getTimetable.return_value = []
                await tool.function(self.ctx, 2025, semester)
                method = self.client.getGrades if tool.name == "get_course_grades" else self.client.getTimetable
                method.assert_called_with(2025, code)
            for invalid in (1, 2, 3, 12, 16, "1", "3", "autumn", ""):
                with self.assertRaises(ToolFailed):
                    await tool.function(self.ctx, 2025, invalid)

    async def test_grade_projection_preserves_status_and_drops_identity(self) -> None:
        self.client.getGrades.return_value = [
            {"kch": "DEMO", "kcmc": "示例课", "xf": "3.0", "cj": "95", "jd": "4.3",
             "xm": "synthetic-student", "xh": "synthetic-number", "userModel": {"secret": "hidden"},
             "bfzcj": "95", "xfjd": "12.9", "bzxx": "新系统录入"},
            {"kch": "DEMO", "cj": "W", "cjbz": "中期退课", "jd": "", "xf": 2},
            {"cj": "0", "cjbz": "缺考", "jd": "0"},
            {"cj": "P", "jd": "NaN", "xf": "Infinity"},
            {"cjbz": "缓考"},
            {"cj": "缺考", "cjbz": "缺考"},
            {},
        ]
        result = await self.tools["get_course_grades"].function(self.ctx, 2025, "fall")
        rows = json.loads(result)
        self.assertTrue(all(set(row) == {"course_code", "course_name", "credits", "grade", "gpa"} for row in rows))
        self.assertEqual(rows[0], {"course_code": "DEMO", "course_name": "示例课", "credits": 3, "grade": "95", "gpa": 4.3})
        self.assertEqual([row["grade"] for row in rows], ["95", "W（中期退课）", "0（缺考）", "P", "缓考", "缺考", ""])
        self.assertEqual(rows[2]["gpa"], 0)
        self.assertIsNone(rows[3]["gpa"])
        self.assertIsNone(rows[3]["credits"])
        self.assertNotIn("synthetic-student", result)
        self.assertNotIn("synthetic-number", result)
        self.assertNotIn("hidden", result)

    async def test_schedule_preserves_timing_exceptions_and_teacher_semantics(self) -> None:
        self.client.getTimetable.return_value = [
            {"kch": "DEMO", "kcmc": "示例课", "jsxm": "教师甲；教师乙;教师甲", "xm": "not-the-teacher",
             "xqj": "1", "jc": "5-8节", "jcs": "5-8", "zcd": "1-15周(单)",
             "cdmc": "示例楼101", "xqmc": "示例校区", "xkbz": "周末为虚拟排课，时间另行通知",
             "xh": "synthetic-number", "oldzc": 65535, "jxbzc": "synthetic-major"},
            {"kch": "DEMO", "xm": "教师丙", "jgh": "synthetic-teacher-id", "xqjmc": "星期天", "jcor": "9-10", "zcd": "3周,7周,11周", "cdmc": "不排教室"},
            {"xqj": "另行通知", "jcs": "另行通知"},
            {},
            {"xm": "synthetic-student-secret", "xh": "synthetic-student-id", "jgh": "teacher-id"},
        ]
        result = await self.tools["get_class_schedule"].function(self.ctx, 2025, "fall")
        rows = json.loads(result)
        self.assertTrue(all(set(row) == {"course_code", "course_name", "teachers", "time", "classroom"} for row in rows))
        self.assertEqual(rows[0]["teachers"], ["教师甲", "教师乙"])
        self.assertEqual(rows[0]["time"], {"weekday": "monday", "periods": "5-8", "weeks": "1-15周(单)", "note": "周末为虚拟排课，时间另行通知"})
        self.assertEqual(rows[0]["classroom"], {"name": "示例楼101", "campus": "示例校区"})
        self.assertEqual(rows[1]["teachers"], ["教师丙"])
        self.assertEqual(rows[1]["time"]["weekday"], "sunday")
        self.assertIsNone(rows[1]["classroom"]["name"])
        self.assertEqual(rows[2]["time"]["periods"], "另行通知")
        self.assertIn("另行通知", rows[2]["time"]["note"])
        self.assertEqual(rows[3]["teachers"], [])
        self.assertEqual(rows[4]["teachers"], [])
        self.assertNotIn("synthetic-student-secret", result)
        self.assertNotIn("synthetic-number", result)
        self.assertNotIn("synthetic-major", result)
        self.assertNotIn("not-the-teacher", result)

    async def test_shared_result_limit_still_marks_truncation(self) -> None:
        self.client.getGrades.return_value = [{"kch": f"DEMO{i}", "kcmc": "示例课程" * 30, "cj": "95"} for i in range(200)]
        result = await self.tools["get_course_grades"].function(self.ctx, 2025, "fall")
        self.assertTrue(normalizeResult(result)["truncated"])

    async def test_real_runner_persists_only_projected_results(self) -> None:
        self.client.getGrades.return_value = [{"kch": "DEMO", "kcmc": "示例课", "cj": "W", "cjbz": "中期退课",
                                               "xm": "synthetic-student-secret", "xh": "synthetic-number-secret",
                                               "userModel": {"identity": "synthetic-user-secret"}}]
        self.client.getTimetable.return_value = [{"kch": "DEMO", "kcmc": "示例课", "jsxm": "示例教师", "xm": "synthetic-student-secret",
                                                  "xh": "synthetic-number-secret", "xqj": "1", "jcs": "1-2", "zcd": "1-16周"}]
        async def stream(messages: list, info: object):
            if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
                yield "done"
            else:
                yield {i: DeltaToolCall(name=name, json_args=json.dumps({"academic_year": 2025, "semester": "fall"}), tool_call_id=f"call-{i}")
                       for i, name in enumerate(("get_course_grades", "get_class_schedule"))}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.db"
            repo = ConversationRepository(path)
            await repo.initialize()
            await repo.create(ConversationRecord(owner_type="chat", owner_id="test", title="synthetic"))
            context = SimpleNamespace(build=lambda owner, include_skills=True: [ModelRequest(parts=[SystemPromptPart(content="synthetic instructions")]), *owner.history])
            runner = PydanticConversationRunner(repository=repo, context_builder=context, jwxt_client=self.client)
            await runner.runStream("chat", "test", "synthetic request", model=FunctionModel(stream_function=stream))
            saved = await repo.get("chat", "test")
            returns = [part for message in saved.history for part in message.parts if isinstance(part, ToolReturnPart)]
            self.assertEqual({part.tool_name for part in returns}, {"get_course_grades", "get_class_schedule"})
            self.assertTrue(all(part.outcome == "success" for part in returns))
            with sqlite3.connect(path) as connection:
                dump = "\n".join(connection.iterdump())
            for secret in ("synthetic-student-secret", "synthetic-number-secret", "synthetic-user-secret"):
                self.assertNotIn(secret, dump)
            self.assertIn("中期退课", dump)
            self.assertIn("示例教师", dump)
