"""Behavioral regressions using synthetic credentials and temporary task data."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from apscheduler.triggers.cron import CronTrigger
from PyQt6.QtNetwork import QNetworkCookie

from app.webgui.SJTUAuthCapture import _cookieName, _cookieValue
from agent.approval.PermissionPolicy import PermissionPolicy
from agent.approval.PermissionsConfig import PermissionsConfig, Rule
from agent.approval.Safety import SAFETY_READ_ONLY
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient, ShuiyuanApiError
from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig
from agent.scheduler.SchedulerManager import SchedulerManager
from tests.test_scheduler_history import _Owners, _Runner


class DownloadCredentialTest(unittest.TestCase):
    def test_each_redirect_recomputes_credentials(self) -> None:
        seen: list[tuple[str, bool]] = []
        def get(url: str, **kwargs: object) -> httpx.Response:
            seen.append((url, "User-Api-Key" in kwargs["headers"]))
            headers = {"Location": "https://cdn.example/image"} if len(seen) == 1 else {}
            return httpx.Response(302 if headers else 200, headers=headers, content=b"image", request=httpx.Request("GET", url))
        client = ShuiyuanClient(ShuiyuanConfig(site_url="https://forum.example", api_key="synthetic"))
        with patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get", side_effect=get):
            self.assertEqual(client.download("https://forum.example/secure-upload"), b"image")
        self.assertEqual(seen, [("https://forum.example/secure-upload", True), ("https://cdn.example/image", False)])

    def test_similar_hosts_ports_and_downgrades_are_anonymous(self) -> None:
        client = ShuiyuanClient(ShuiyuanConfig(site_url="https://forum.example", api_key="synthetic"))
        for url in ("https://forum.example.attacker.test/image", "http://forum.example/image", "https://forum.example:444/image", "https://forum.example:0/image"):
            with self.subTest(url=url), patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get") as get:
                get.return_value = httpx.Response(200, request=httpx.Request("GET", url))
                client.download(url)
                self.assertNotIn("User-Api-Key", get.call_args.kwargs["headers"])
        with self.assertRaises(ShuiyuanApiError):
            client.download("https://forum.example@attacker.test/image")

    def test_relative_redirect_and_loop_limit(self) -> None:
        client = ShuiyuanClient(ShuiyuanConfig(site_url="https://forum.example", api_key="synthetic"))
        def get(url: str, **kwargs: object) -> httpx.Response:
            return httpx.Response(302, headers={"Location":"/again"}, request=httpx.Request("GET", url))
        with patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get", side_effect=get) as request:
            with self.assertRaisesRegex(ShuiyuanApiError, "Too many"):
                client.download("https://forum.example/start")
            self.assertEqual(request.call_args.args[0], "https://forum.example/again")
            self.assertEqual(request.call_count, 21)


class GuiBackendContractTest(unittest.TestCase):
    def test_real_qt_cookie_values_are_decoded(self) -> None:
        cookie = QNetworkCookie(b"JSESSIONID", b"synthetic-cookie")
        self.assertEqual((_cookieName(cookie), _cookieValue(cookie)), ("JSESSIONID", "synthetic-cookie"))

    def test_encoded_literal_rule_does_not_allow_other_commands(self) -> None:
        policy = PermissionPolicy(PermissionsConfig(allow=[Rule(tool="run_command", pattern='echo "[*]"')]))
        self.assertEqual(policy.decide("run_command", {"command":'echo "*"'}, "shell").action, "allow")
        self.assertEqual(policy.decide("run_command", {"command":'echo "$(id)"'}, "shell").action, "approval")
        # Existing manually configured globs retain their meaning.
        glob = PermissionPolicy(PermissionsConfig(allow=[Rule(tool="run_command", pattern="git *")]))
        self.assertEqual(glob.decide("run_command", {"command":"git status"}, "shell").action, "allow")

    def test_deny_rule_outranks_a_read_only_declaration(self) -> None:
        policy = PermissionPolicy(PermissionsConfig(deny=[Rule(tool="read_shuiyuan", pattern="")]))
        self.assertEqual(policy.decide("read_shuiyuan", {}, SAFETY_READ_ONLY).action, "deny")
        allowed = PermissionPolicy()
        self.assertEqual(allowed.decide("read_shuiyuan", {}, SAFETY_READ_ONLY).action, "allow")

    def test_named_weekdays_match_calendar_and_legacy_numbers_stay_unchanged(self) -> None:
        monday = datetime(2026, 10, 19, 8, tzinfo=timezone.utc)
        for expression, weekday in (("0 9 * * mon", 0), ("0 9 * * sun", 6), ("0 9 * * 1", 1)):
            self.assertEqual(CronTrigger.from_crontab(expression, timezone=timezone.utc).get_next_fire_time(None, monday).weekday(), weekday)
        friday = datetime(2026, 10, 23, 10, tzinfo=timezone.utc)
        self.assertEqual(CronTrigger.from_crontab("0 9 * * mon-fri", timezone=timezone.utc).get_next_fire_time(None, friday).weekday(), 0)


class SchedulerLifecycleRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runner = _Runner()
        self.runner.release.clear()
        self.manager = SchedulerManager(self.runner, _Owners(), tasks_dir=self.root)
        self.task = self.manager.createTask("s1", "original", "original prompt", cron_expression="0 9 * * mon")

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    async def start(self) -> asyncio.Task:
        run = asyncio.create_task(self.manager._runPydanticTrigger(self.task))
        await asyncio.wait_for(self.runner.started.wait(), 2)
        return run

    async def test_cancel_during_run_survives_completion_and_restart(self) -> None:
        run = await self.start()
        self.assertTrue(self.manager.deleteTask(self.task.taskId))
        self.runner.release.set()
        await run
        saved = self.manager.getTask(self.task.taskId)
        self.assertEqual((saved.enabled, saved.status), (False, "canceled"))
        self.assertEqual(self.manager.listRuns(self.task.taskId)[0]["status"], "completed")
        restored = SchedulerManager(self.runner, _Owners(), tasks_dir=self.root)
        self.assertEqual(restored._scheduler._scheduler.get_jobs(), [])

    async def test_finish_preserves_edits_and_disable(self) -> None:
        run = await self.start()
        self.manager.updateTask(self.task.taskId, name="edited", prompt="new prompt", cron_expression="0 10 * * tue", enabled=False)
        self.runner.release.set()
        await run
        saved = self.manager.getTask(self.task.taskId)
        self.assertEqual((saved.name, saved.prompt, saved.cronExpression, saved.enabled, saved.status),
                         ("edited", "new prompt", "0 10 * * tue", False, "disabled"))

    async def test_invalid_edit_preserves_existing_schedule(self) -> None:
        previous = self.manager._scheduler.nextRunTime(self.task.taskId)
        with self.assertRaises(ValueError):
            self.manager.updateTask(self.task.taskId, cron_expression="invalid")
        self.assertEqual(self.manager.getTask(self.task.taskId).cronExpression, "0 9 * * mon")
        self.assertEqual(len(self.manager._scheduler._scheduler.get_jobs()), 1)
        self.assertEqual(self.manager._scheduler.nextRunTime(self.task.taskId), previous)

    async def test_one_shot_completion_stays_disabled_after_restart(self) -> None:
        once = self.manager.createTask("s1", "once", "prompt", run_at="2099-10-18T09:00:00+08:00")
        self.runner.release.set()
        await self.manager._runPydanticTrigger(once)
        saved = self.manager.getTask(once.taskId)
        self.assertEqual((saved.enabled, saved.status), (False, "completed"))
        restored = SchedulerManager(self.runner, _Owners(), tasks_dir=self.root)
        self.assertIsNone(restored._scheduler._scheduler.get_job(once.taskId))

    async def test_legacy_review_never_changes_settings_or_prints_prompts(self) -> None:
        from scripts.audit_legacy_settings import auditSettings
        import json
        config = self.root / "permissions.json"
        config.write_text(json.dumps({"allow":[{"tool":"run_command", "pattern":"echo secret-*"}]}))
        original = config.read_bytes()
        report = auditSettings(config, self.root)
        self.assertEqual(len(report["rules_to_review"]), 1)
        self.assertNotIn("secret", json.dumps(report))
        self.assertEqual(config.read_bytes(), original)

    async def test_owner_deletion_during_run_does_not_recreate_history(self) -> None:
        run = await self.start()
        self.manager.deleteForSession("s1")
        self.runner.release.set()
        await run
        self.assertIsNone(self.manager.getTask(self.task.taskId))
        self.assertEqual(self.manager.listRuns(self.task.taskId), [])

    async def test_cancel_queued_task_prevents_execution(self) -> None:
        self.manager._handleTrigger(self.task)
        self.assertIn(self.task.taskId, self.manager._pending_pydantic)
        self.manager.deleteTask(self.task.taskId)
        self.manager.bindEventLoop(asyncio.get_running_loop())
        await self.manager._runPydanticTrigger(self.task)
        self.assertFalse(self.runner.started.is_set())
        self.assertEqual(self.manager.listRuns(self.task.taskId), [])
        self.manager.unbindEventLoop()
