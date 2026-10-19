"""Tests for the SJTU toolset factory + read-only guards.

Covers:
  - buildAsyncSjtuToolsets: all-None -> [], partial clients -> only enabled toolsets
  - per-site toolset ids (jcourse-async / jwxt-async / icourse-async / mysjtu-async)
  - read-only guard: no tool name matches write verbs or auth_status
  - client-None tool calls raise ToolFailed with a 设置→认证 hint
  - MysjtuBridge: URL allow-list + Phase 1 stub error

Runs with: python -m unittest tests.test_sjtu_toolsets -v
"""

from __future__ import annotations

import asyncio
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from pydantic_ai import ToolFailed  # noqa: E402

from agent.runtime.RunDeps import PydanticRunDeps  # noqa: E402
from agent.tools.AsyncSjtuToolset import buildAsyncSjtuToolsets  # noqa: E402
from agent.integrations.sjtu.MysjtuBridge import MysjtuBridge, MysjtuBridgeError  # noqa: E402

#: Write verbs that must never appear in a read-only SJTU tool name.
_WRITE_VERBS = re.compile(
    r"submit|create|post|vote|reply|upload|delete|overwrite|edit|shell|auth_status",
    re.IGNORECASE,
)


def _ctx(**deps_kwargs) -> SimpleNamespace:
    return SimpleNamespace(
        deps=PydanticRunDeps(owner_id="test", owner_type="chat", owner=None, **deps_kwargs)
    )


def _toolNames(toolsets) -> list[str]:
    names: list[str] = []
    for toolset in toolsets:
        names.extend(toolset.tools.keys())
    return names


class SjtuToolsetsTests(unittest.TestCase):
    def test_all_none_returns_empty(self) -> None:
        self.assertEqual(buildAsyncSjtuToolsets(), [])

    def test_partial_clients_return_only_enabled(self) -> None:
        toolsets = buildAsyncSjtuToolsets(jcourse_client=object())
        self.assertEqual([t.id for t in toolsets], ["jcourse-async"])

    def test_all_clients_return_all_toolsets(self) -> None:
        toolsets = buildAsyncSjtuToolsets(
            jcourse_client=object(),
            jwxt_client=object(),
            icourse_client=object(),
            mysjtu_browser=object(),
        )
        ids = [t.id for t in toolsets]
        self.assertEqual(ids, ["jcourse-async", "jwxt-async", "icourse-async", "mysjtu-async"])

    def test_no_write_verbs_or_auth_status(self) -> None:
        toolsets = buildAsyncSjtuToolsets(
            jcourse_client=object(),
            jwxt_client=object(),
            icourse_client=object(),
            mysjtu_browser=object(),
        )
        names = _toolNames(toolsets)
        self.assertGreaterEqual(len(names), 13)
        for name in names:
            self.assertFalse(
                _WRITE_VERBS.search(name),
                f"{name} 疑似写操作或认证状态工具(只读约束违反)",
            )

    def test_jcourse_unconfigured_raises_with_hint(self) -> None:
        toolsets = buildAsyncSjtuToolsets()  # no clients at all -> no tools
        self.assertEqual(toolsets, [])
        # Simulate the runner path where the toolset exists but deps lacks the client.
        ts = buildAsyncSjtuToolsets(jcourse_client=object())[0]
        fn = ts.tools["jcourse_search_courses"].function
        with self.assertRaises(ToolFailed) as ctx:
            asyncio.run(fn(_ctx(jcourse_client=None), "数学"))
        self.assertIn("设置→认证", str(ctx.exception))

    def test_jwxt_unconfigured_raises_with_hint(self) -> None:
        ts = buildAsyncSjtuToolsets(jwxt_client=object())[0]
        fn = ts.tools["get_class_schedule"].function
        with self.assertRaises(ToolFailed) as ctx:
            asyncio.run(fn(_ctx(jwxt_client=None), 2025, "fall"))
        self.assertIn("设置→认证", str(ctx.exception))

    def test_icourse_unconfigured_raises_with_hint(self) -> None:
        ts = buildAsyncSjtuToolsets(icourse_client=object())[0]
        fn = ts.tools["icourse_list_courses"].function
        with self.assertRaises(ToolFailed) as ctx:
            asyncio.run(fn(_ctx(icourse_client=None)))
        self.assertIn("设置→认证", str(ctx.exception))


class SjtuToolExecutionTests(unittest.IsolatedAsyncioTestCase):
    """Tools must consume deps.<site>_client - regression for the run deps wiring."""

    async def test_jcourse_tool_uses_deps_client_when_configured(self) -> None:
        from agent.tools.AsyncJCourseToolset import buildAsyncJCourseToolset
        fake = mock.Mock()
        fake.searchTeachers.return_value = {"departments": [], "teachers": ["刘为"]}
        deps = PydanticRunDeps(
            owner_id="t", owner_type="chat", owner=None, jcourse_client=fake
        )
        ctx = SimpleNamespace(deps=deps)
        ts = buildAsyncJCourseToolset()
        fn = ts.tools["jcourse_search_teachers"].function
        result = await fn(ctx, "刘为")
        fake.searchTeachers.assert_called_once_with("刘为")
        self.assertIn("刘为", result)

    async def test_jwxt_tool_uses_deps_client_when_configured(self) -> None:
        from agent.tools.AsyncJwxtToolset import buildAsyncJwxtToolset
        fake = mock.Mock()
        fake.getTimetable.return_value = [{"kcmc": "高等数学I"}]
        deps = PydanticRunDeps(
            owner_id="t", owner_type="chat", owner=None, jwxt_client=fake
        )
        ctx = SimpleNamespace(deps=deps)
        ts = buildAsyncJwxtToolset()
        fn = ts.tools["get_class_schedule"].function
        result = await fn(ctx, 2025, "fall")
        fake.getTimetable.assert_called_once_with(2025, 3)
        self.assertIn("高等数学I", result)


class SjtuHotReloadTests(unittest.TestCase):
    """PydanticConversationRunner.updateSjtuClients swaps clients for the next run."""

    def test_update_sjtu_clients_swaps_attributes(self) -> None:
        from agent.runtime.ConversationRunner import PydanticConversationRunner
        runner = PydanticConversationRunner(
            repository=object(), context_builder=None
        )
        with runner._clients.acquire() as clients:
            self.assertIsNone(clients["jcourse_client"])
        fake = object()
        runner.updateSjtuClients(jcourse_client=fake)
        with runner._clients.acquire() as clients:
            self.assertIs(clients["jcourse_client"], fake)
        runner.updateSjtuClients(jcourse_client=None)
        with runner._clients.acquire() as clients:
            self.assertIsNone(clients["jcourse_client"])


class ChatExposureTests(unittest.TestCase):
    """The same tool metadata drives Chat exposure in every entry point."""

    def test_all_sjtu_tools_allow_chat_profile(self) -> None:
        from agent.runtime.ToolProfiles import CHAT_PROFILE, exposedToolNames
        from agent.tools.AsyncSjtuToolset import buildAsyncSjtuToolsets
        toolsets = buildAsyncSjtuToolsets(
            jcourse_client=object(),
            jwxt_client=object(),
            icourse_client=object(),
            mysjtu_browser=object(),
        )
        for toolset in toolsets:
            self.assertEqual(set(toolset.tools), set(exposedToolNames(toolset, CHAT_PROFILE)))


class MysjtuBridgeTests(unittest.TestCase):
    def test_validate_url_allowlist(self) -> None:
        bridge = MysjtuBridge()
        self.assertTrue(bridge.validateUrl("https://my.sjtu.edu.cn/home"))
        self.assertTrue(bridge.validateUrl("https://sub.my.sjtu.edu.cn/x"))
        self.assertFalse(bridge.validateUrl("https://evil.com"))
        self.assertFalse(bridge.validateUrl("https://sjtu.edu.cn.evil.com/"))

    def test_browse_raises_stub_for_valid_url(self) -> None:
        bridge = MysjtuBridge()
        with self.assertRaises(MysjtuBridgeError) as ctx:
            import asyncio
            asyncio.run(bridge.browse("https://my.sjtu.edu.cn/home"))
        self.assertIn("桌面应用", str(ctx.exception))

    def test_browse_rejects_non_allowlisted_url(self) -> None:
        bridge = MysjtuBridge()
        with self.assertRaises(MysjtuBridgeError) as ctx:
            import asyncio
            asyncio.run(bridge.browse("https://evil.com/steal"))
        self.assertIn("拒绝访问", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
