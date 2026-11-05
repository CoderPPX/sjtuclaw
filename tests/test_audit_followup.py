"""Regression coverage for the October 19 audit; all credentials/data are synthetic."""
from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
import importlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
from pydantic_ai import ApprovalRequired, ToolFailed
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset

from agent.approval.PermissionPolicy import PermissionPolicy
from agent.conversations.Conversation import OwnerKey
from agent.conversations.ConversationRepository import ConversationRepository
from agent.conversations.ConversationService import ConversationService
from agent.integrations.canvas.CanvasClient import CanvasClient
from agent.integrations.mcp.MCPConfig import MCPServerConfig
from agent.integrations.mcp.PydanticMCP import buildPydanticMcpToolsets
from agent.runtime.RunDeps import toolPermission
from agent.runtime.RunRegistry import RunRegistry
from agent.scheduler.SchedulerManager import SchedulerManager
from tests import test_native_runtime as native_fixture
from tests.test_native_runtime import modelCalling


class McpPermissionRefreshTest(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_uses_current_tool_permission_in_both_directions(self) -> None:
        toolset = buildPydanticMcpToolsets([MCPServerConfig(
            id="audit", transport="streamable_http", url="https://mcp.invalid/mcp")])[0]
        deps = SimpleNamespace(run_id="r", owner_type="session", owner_id="s",
            owner=SimpleNamespace(approval_mode="full"), permission_policy=PermissionPolicy())
        ctx = SimpleNamespace(deps=deps, tool_call_approved=False)
        executed: list[str] = []
        async def execute(name: str, args: dict) -> str:
            executed.append(name)
            return "checked"
        for mode, error in (("plan", ToolFailed), ("ask", ApprovalRequired)):
            with self.subTest(mode=mode), toolPermission(deps, mode), self.assertRaises(error):
                await toolset.wrapped.process_tool_call(ctx, execute, "synthetic_write", {})
        self.assertEqual(executed, [])
        deps.owner.approval_mode = "plan"
        with toolPermission(deps, "full"):
            self.assertEqual(await toolset.wrapped.process_tool_call(ctx, execute, "synthetic_write", {}), "checked")


class CanvasCredentialBoundaryTest(unittest.TestCase):
    def test_download_credentials_are_recomputed_for_each_origin_and_redirect(self) -> None:
        for destination in ("https://storage.invalid/file", "https://canvas.invalid:8443/file",
                            "http://canvas.invalid/file", "https://canvas.invalid.evil/file"):
            with self.subTest(destination=destination), tempfile.TemporaryDirectory() as tmp:
                seen: list[httpx.Request] = []
                def handler(request: httpx.Request) -> httpx.Response:
                    seen.append(request)
                    if request.url.path == "/api/v1/files/7":
                        return httpx.Response(200, json={"id":7, "url":destination})
                    if request.url.path == "/file":
                        return httpx.Response(302, headers={"Location":"https://canvas.invalid/return"})
                    if request.url.path == "/return":
                        return httpx.Response(302, headers={"Location":"https://storage.invalid/final"})
                    return httpx.Response(200, content=b"synthetic")
                client = CanvasClient("https://canvas.invalid", "SYNTHETIC", transport=httpx.MockTransport(handler))
                try:
                    client.downloadFile(7, str(Path(tmp)/"file"))
                finally:
                    client.close()
                self.assertEqual([r.headers.get("authorization") for r in seen],
                                 ["Bearer SYNTHETIC", None, "Bearer SYNTHETIC", None])

    def test_absolute_pagination_and_confirmation_urls_do_not_receive_token(self) -> None:
        seen: list[httpx.Request] = []
        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            if request.url.path == "/api/v1/courses":
                return httpx.Response(200, json=[], headers={"Link":'<https://storage.invalid/next>; rel="next"'})
            return httpx.Response(200, json=[])
        client = CanvasClient("https://canvas.invalid", "SYNTHETIC", transport=httpx.MockTransport(handler))
        try:
            client._getAllPages("/api/v1/courses")
            client._getJson("https://storage.invalid/confirm")
            client._postJson("https://storage.invalid/confirm", data={})
        finally:
            client.close()
        self.assertTrue(all("authorization" not in r.headers for r in seen if r.url.host == "storage.invalid"))


class SchedulerAdmissionTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = native_fixture.NativeRunnerTest.asyncSetUp
    asyncTearDown = native_fixture.NativeRunnerTest.asyncTearDown
    runner = native_fixture.NativeRunnerTest.runner

    def manager(self, runner: object) -> SchedulerManager:
        return SchedulerManager(runner, ConversationService(self.repo, "session"),
            chat_manager=ConversationService(self.repo, "chat"), tasks_dir=self.root/"tasks")

    def once(self, manager: SchedulerManager, owner_type: str = "chat") -> object:
        return manager.createTask(owner_type, "once", "original prompt", owner_type=owner_type,
            run_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat())

    async def queued(self, manager: SchedulerManager, task: object) -> None:
        for _ in range(100):
            if manager.getTask(task.taskId).status == "queued":
                return
            await asyncio.sleep(.01)
        self.fail("Task did not queue")

    async def test_busy_owner_queues_then_executes_latest_prompt_once(self) -> None:
        runner = self.runner(model_resolver=lambda owner: TestModel(call_tools=[], custom_output_text="done"))
        manager = self.manager(runner)
        task = self.once(manager)
        async with runner.ownerMutation("chat", "chat"):
            execution = asyncio.create_task(manager._runPydanticTrigger(task))
            await self.queued(manager, task)
            manager.updateTask(task.taskId, prompt="edited while queued")
            await asyncio.sleep(.3)
            self.assertEqual(manager.listRuns(task.taskId), [])
            self.assertTrue(manager.getTask(task.taskId).enabled)
        await asyncio.wait_for(execution, 3)
        self.assertEqual(len(manager.listRuns(task.taskId)), 1)
        from agent.conversations.HistoryCodec import historyToMessages
        rows = historyToMessages((await self.repo.get("chat", "chat")).history)
        self.assertEqual([r["content"] for r in rows if r["type"] == "user"], ["edited while queued"])
        self.assertEqual(manager.getTask(task.taskId).status, "completed")
        await runner.aclose()

    async def test_cancel_disable_and_delete_queued_tasks_do_not_consume_a_run(self) -> None:
        for operation in ("cancel", "disable", "delete"):
            runner = self.runner(model_resolver=lambda owner: TestModel(call_tools=[]))
            manager = self.manager(runner)
            task = self.once(manager)
            async with runner.ownerMutation("chat", "chat"):
                execution = asyncio.create_task(manager._runPydanticTrigger(task))
                await self.queued(manager, task)
                if operation == "cancel": manager.deleteTask(task.taskId)
                elif operation == "disable": manager.disableTask(task.taskId)
                else: manager.deleteForSession("chat")
                await asyncio.wait_for(execution, 3)
            self.assertEqual(manager.listRuns(task.taskId), [])
            await runner.aclose()
            if operation != "delete": manager.deleteForSession("chat")

    async def test_workspace_and_capacity_contention_are_queued(self) -> None:
        for capacity in (False, True):
            registry = RunRegistry(max_concurrent_runs=1 if capacity else 16)
            runner = self.runner(run_registry=registry,
                model_resolver=lambda owner: TestModel(call_tools=[], custom_output_text="done"))
            manager = self.manager(runner)
            task = self.once(manager, "session")
            async with registry.hold(OwnerKey(owner_type="chat", owner_id="chat"), str(self.root)):
                execution = asyncio.create_task(manager._runPydanticTrigger(task))
                await self.queued(manager, task)
                await asyncio.sleep(.3)
                self.assertFalse(execution.done())
            await asyncio.wait_for(execution, 3)
            self.assertEqual(manager.getTask(task.taskId).status, "completed")
            await runner.aclose()
            manager.deleteForSession("session")

    async def test_cancellation_before_submission_has_no_execution_history(self) -> None:
        runner = self.runner(model_resolver=lambda owner: TestModel(call_tools=[]))
        manager = self.manager(runner)
        task = self.once(manager)
        manager.deleteTask(task.taskId)
        await manager._runPydanticTrigger(task)
        self.assertEqual(manager.listRuns(task.taskId), [])
        await runner.aclose()

    async def test_limit_outcome_agrees_with_native_run(self) -> None:
        tools = FunctionToolset()
        @tools.tool_plain(metadata={"modes":["chat","session"]})
        def probe() -> str:
            return "checked"
        runner = self.runner(extra_toolsets=[tools], model_resolver=lambda owner: modelCalling("probe", {}),
            runtime_config=SimpleNamespace(maxModelRequestsPerRun=1))
        manager = self.manager(runner)
        task = self.once(manager)
        await manager._runPydanticTrigger(task)
        with sqlite3.connect(self.root/"db.sqlite") as db:
            native_id, native = db.execute("SELECT run_id, status FROM runs").fetchone()
        self.assertEqual((native, manager.getTask(task.taskId).status, manager.listRuns(task.taskId)[0]["status"]),
                         ("limited", "limited", "limited"))
        self.assertEqual(manager.listRuns(task.taskId)[0]["run_id"], native_id)
        await runner.aclose()


class CredentialCommitTest(unittest.IsolatedAsyncioTestCase):
    async def test_jcourse_validation_merges_latest_cookies(self) -> None:
        module = importlib.import_module("agent.integrations.sjtu.SjtuConfig")
        from gateway.AuthRouter import AuthRouter, JCourseKeyPayload
        entered, release = threading.Event(), threading.Event()
        class Client:
            def __init__(self, *args: object) -> None: pass
            def getCurrentUser(self) -> dict:
                entered.set()
                if not release.wait(5): raise RuntimeError("test release missing")
                return {"id":"synthetic"}
            def close(self) -> None: pass
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "SJTU_CONFIG_PATH", Path(tmp)/"sjtu.json"), patch("gateway.AuthRouter.JCourseClient", Client):
            module.saveSjtuConfig(module.SjtuConfig())
            endpoint = next(r.endpoint for r in AuthRouter().createRouter().routes if r.path == "/auth/sjtu/jcourse")
            saving = asyncio.create_task(endpoint(JCourseKeyPayload(api_key="jc_synthetic")))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                module.updateSjtuConfig(lambda c: setattr(c.jwxt, "cookies", {"JSESSIONID":"new-synthetic"}))
            finally:
                release.set()
            await saving
            latest = module.loadSjtuConfig()
            self.assertEqual(latest.jwxt.cookies, {"JSESSIONID":"new-synthetic"})
            self.assertEqual(latest.jcourse.api_key, "jc_synthetic")

    async def test_failed_atomic_commit_preserves_previous_credentials(self) -> None:
        module = importlib.import_module("agent.integrations.sjtu.SjtuConfig")
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "SJTU_CONFIG_PATH", Path(tmp)/"sjtu.json"):
            module.saveSjtuConfig(module.SjtuConfig())
            before = module.SJTU_CONFIG_PATH.read_bytes()
            with patch("agent.persistence.os.replace", side_effect=OSError("synthetic")), self.assertRaises(OSError):
                module.updateSjtuConfig(lambda c: setattr(c.jcourse, "api_key", "jc_synthetic"))
            self.assertEqual(module.SJTU_CONFIG_PATH.read_bytes(), before)


class ConcurrencyMergeTest(unittest.TestCase):
    def test_two_threads_merge_instead_of_overwriting(self) -> None:
        """A slow writer must not clobber a change made while it was writing."""
        module = importlib.import_module("agent.integrations.sjtu.SjtuConfig")
        realWrite = module.atomicWriteJson
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "SJTU_CONFIG_PATH", Path(tmp)/"sjtu.json"):
            module.saveSjtuConfig(module.SjtuConfig())
            def slowWrite(path, data):
                time.sleep(0.2)
                realWrite(path, data)
            def setJwxt(config) -> None:
                config.jwxt.cookies = {"a": "1"}
            def setKey(config) -> None:
                config.jcourse.api_key = "k"
            with patch.object(module, "atomicWriteJson", slowWrite):
                writer = threading.Thread(target=module.updateSjtuConfig, args=(setJwxt,))
                writer.start()
                time.sleep(0.05)
                module.updateSjtuConfig(setKey)
                writer.join(5)
            latest = module.loadSjtuConfig()
            self.assertEqual((latest.jwxt.cookies, latest.jcourse.api_key), ({"a": "1"}, "k"))


class PrivateFilePermissionTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_hardening_makes_existing_secrets_owner_only(self) -> None:
        from app.runtime import hardenPrivateFiles
        with tempfile.TemporaryDirectory() as tmp, patch("app.runtime._PRIVATE_FILES", ("secret.json",)):
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                Path("secret.json").write_text("{}", encoding="utf-8")
                os.chmod("secret.json", 0o644)
                hardenPrivateFiles()
                self.assertEqual(oct(Path("secret.json").stat().st_mode & 0o777), "0o600")
            finally:
                os.chdir(cwd)


class LegacyFailureIsolationTest(unittest.TestCase):
    def test_damaged_files_do_not_block_healthy_import_or_tombstones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root/"legacy"
            legacy.mkdir()
            for name, content in (("a-broken", "{"), ("b-no-id", "{}"), ("c-wrong-type", "[]"),
                                  ("d-good", json.dumps({"chat_id":"good","messages":[]}))):
                (legacy/f"{name}.json").write_text(content)
            originals = {p.name:p.read_bytes() for p in legacy.iterdir()}
            repo = ConversationRepository(root/"db")
            self.assertEqual(repo.migrateLegacyTreeSync(chats_root=legacy), (1, 3))
            self.assertEqual(repo.migrateLegacyTreeSync(chats_root=legacy), (0, 4))
            repo.deleteSync("chat", "good")
            self.assertEqual(repo.migrateLegacyTreeSync(chats_root=legacy), (0, 4))
            self.assertEqual({p.name:p.read_bytes() for p in legacy.iterdir()}, originals)
