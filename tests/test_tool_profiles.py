"""Native schema visibility and calls against synthetic tools/models/owners."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.messages import ModelRequest, RetryPromptPart, SystemPromptPart, ToolReturnPart, ToolSearchReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage

from agent.approval.PermissionPolicy import PermissionPolicy
from agent.approval.PermissionsConfig import PermissionsConfig, Rule
from agent.conversations.Conversation import ConversationRecord
from agent.conversations.ConversationRepository import ConversationRepository
from agent.integrations.mcp.MCPConfig import MCPServerConfig
from agent.integrations.mcp.PydanticMCP import buildPydanticMcpToolsets
from agent.runtime.ConversationRunner import PydanticConversationRunner
from agent.runtime.RunDeps import PydanticRunDeps
from agent.runtime.ToolProfiles import (
    CHAT_PROFILE, SESSION_PROFILE, ToolExposureError, buildHarnessToolsets,
    exposedToolNames, harnessProfile,
)
from agent.tools.AsyncAttachmentToolset import buildAsyncAttachmentToolset
from agent.tools.AsyncCanvasToolset import buildAsyncCanvasToolset
from agent.tools.AsyncShuiyuanToolset import buildAsyncShuiyuanToolset


def dependencies(mode: str, **kwargs) -> PydanticRunDeps:
    owner = ConversationRecord(owner_type=mode, owner_id="synthetic", title="Synthetic",
                               workspace_path="/tmp" if mode == "session" else None)
    return PydanticRunDeps(owner_type=mode, owner_id=owner.owner_id, owner=owner, **kwargs)


async def definitions(toolsets, deps):
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
    result = {}
    for toolset in toolsets:
        result.update({name: tool.tool_def for name, tool in (await toolset.get_tools(ctx)).items()})
    return result


class ExposureDeclarationTest(unittest.IsolatedAsyncioTestCase):
    async def test_all_configured_tools_obey_profile_and_loading_policy(self):
        groups = {name:object() for name in (
            "workspace_manager", "skill_registry", "attachment_service", "interaction_broker",
            "workflow_registry", "canvas_client", "shuiyuan_client", "web_search_client",
            "comfyui_client", "jcourse_client", "jwxt_client", "icourse_client", "mysjtu_browser")}
        by_mode = {}
        for mode in ("chat", "session"):
            deps = dependencies(mode, **groups)
            tools = await definitions(buildHarnessToolsets(harnessProfile(mode), deps), deps)
            by_mode[mode] = tools
            self.assertTrue(tools)
            self.assertTrue(all(tool.defer_loading == (mode == "session") for tool in tools.values()))
            self.assertNotIn("create_shuiyuan_topic", tools)
            self.assertNotIn("check_shuiyuan_replies", tools)
            self.assertIn("reply_shuiyuan", tools)
        self.assertNotIn("run_command", by_mode["chat"])
        self.assertNotIn("canvas_submit_assignment", by_mode["chat"])
        self.assertNotIn("copy_attachment_to_workspace", by_mode["chat"])
        self.assertIn("run_command", by_mode["session"])
        self.assertIn("select_skill", by_mode["session"])
        self.assertIn("canvas_submit_assignment", by_mode["session"])
        self.assertIn("create_download", by_mode["session"])
        self.assertEqual(by_mode["chat"]["read_attachment"].parameters_json_schema,
                         by_mode["session"]["read_attachment"].parameters_json_schema)

    async def test_unconfigured_groups_and_empty_attachments(self):
        self.assertEqual(buildHarnessToolsets(CHAT_PROFILE, dependencies("chat")), [])
        service = Mock()
        service.list.return_value = []
        deps = dependencies("chat", attachment_service=service)
        tools = await definitions(buildHarnessToolsets(CHAT_PROFILE, deps), deps)
        self.assertEqual(set(tools), {"read_attachment"})
        service.list.assert_not_called()

    async def test_restrictions_never_enable_a_tool_or_change_its_mode(self):
        for mode in ("chat", "session"):
            deps = dependencies(mode, canvas_client=object(), attachment_service=object())
            tools = await definitions(buildHarnessToolsets(harnessProfile(mode), deps,
                restrictions=frozenset({"canvas_submit_assignment", "unknown", "read_attachment"})), deps)
            expected = {"read_attachment"} | ({"canvas_submit_assignment"} if mode == "session" else set())
            self.assertEqual(set(tools), expected)
            self.assertEqual(buildHarnessToolsets(harnessProfile(mode), deps, restrictions=frozenset()), [])
        with self.assertRaises(ToolExposureError):
            buildHarnessToolsets(SESSION_PROFILE, dependencies("chat"))

    async def test_mcp_is_session_only_and_filters_final_names(self):
        external = FunctionToolset()
        @external.tool_plain(name="mcp__fake_ping", metadata={"modes":["chat"]})
        def ping() -> str:
            return "synthetic"
        for mode in ("chat", "session"):
            deps = dependencies(mode)
            tools = await definitions(buildHarnessToolsets(harnessProfile(mode), deps, mcp_toolsets=[external]), deps)
            self.assertEqual(set(tools), {"mcp__fake_ping"} if mode == "session" else set())
        deps = dependencies("session")
        tools = await definitions(buildHarnessToolsets(SESSION_PROFILE, deps,
            mcp_toolsets=[external], restrictions=frozenset({"ping"})), deps)
        self.assertEqual(tools, {})

    def test_missing_declarations_and_duplicate_names_fail_closed(self):
        missing = FunctionToolset()
        @missing.tool_plain
        def unspecified() -> str:
            return "never executed"
        with self.assertRaisesRegex(ToolExposureError, "exposure"):
            exposedToolNames(missing, CHAT_PROFILE)
        declared = FunctionToolset()
        @declared.tool_plain(metadata={"modes":["chat","session"]})
        def duplicate() -> str:
            return "never executed"
        with self.assertRaisesRegex(ToolExposureError, "Duplicate"):
            buildHarnessToolsets(CHAT_PROFILE, dependencies("chat"), extra_toolsets=[declared, declared])

    def test_disabled_definitions_remain_callable_only_outside_harness(self):
        for profile in (CHAT_PROFILE, SESSION_PROFILE):
            for toolset in (buildAsyncCanvasToolset(), buildAsyncAttachmentToolset(), buildAsyncShuiyuanToolset()):
                names = exposedToolNames(toolset, profile)
                self.assertNotIn("create_shuiyuan_topic", names)
                self.assertNotIn("check_shuiyuan_replies", names)


class ActualHarnessSchemaTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.repo = ConversationRepository(self.root/"synthetic.db")
        await self.repo.initialize()
        for mode in ("chat", "session"):
            await self.repo.create(ConversationRecord(owner_type=mode, owner_id=mode, title="Synthetic",
                workspace_path=str(self.root) if mode == "session" else None))
        self.calls = []
        self.tools = FunctionToolset()
        @self.tools.tool_plain(metadata={"modes":["chat","session"]})
        def probe(value: int) -> str:
            """Echo a synthetic test value."""
            self.calls.append(("probe", value))
            return str(value)
        @self.tools.tool_plain(metadata={"modes":["session"]})
        def session_only() -> str:
            self.calls.append(("session_only", None))
            return "private"
        @self.tools.tool_plain(metadata={"modes":["chat","session"], "enabled":False})
        def retired_probe() -> str:
            self.calls.append(("retired_probe", None))
            return "disabled"
        context = SimpleNamespace(build=lambda owner, include_skills=True: [
            ModelRequest(parts=[SystemPromptPart(content="Synthetic instructions")]), *owner.history])
        self.runner = PydanticConversationRunner(context_builder=context, repository=self.repo, extra_toolsets=[self.tools])

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_chat_eager_session_search_then_call_preserves_native_protocol(self):
        schemas = {}
        for mode in ("chat", "session"):
            snapshots = []
            async def stream(messages, info):
                visible = {tool.name:tool for tool in info.function_tools}
                snapshots.append(set(visible))
                if any(isinstance(part, ToolReturnPart) and part.tool_name == "probe" for message in messages for part in message.parts):
                    yield "done"
                elif "probe" not in visible:
                    self.assertEqual(set(visible), {"search_tools"})
                    yield {0:DeltaToolCall(name="search_tools", json_args='{"queries":["probe"]}', tool_call_id="discover")}
                else:
                    schemas[mode] = visible["probe"].parameters_json_schema
                    self.assertNotIn("retired_probe", visible)
                    yield {0:DeltaToolCall(name="probe", json_args='{"value":7}', tool_call_id="invoke")}
            result = await self.runner.runStream(mode, mode, "synthetic", model=FunctionModel(stream_function=stream))
            self.assertEqual(result, "done")
            if mode == "chat":
                self.assertEqual(snapshots[0], {"probe"})
            else:
                self.assertEqual(snapshots[0], {"search_tools"})
                saved = await self.repo.get(mode, mode)
                returns = [part for message in saved.history for part in message.parts if isinstance(part, ToolSearchReturnPart)]
                self.assertTrue(returns)
                self.assertIn("discovered_tools", returns[0].content)
                self.assertNotIn("truncated", returns[0].content)
        self.assertEqual(schemas["chat"], schemas["session"])
        self.assertEqual(self.calls, [("probe", 7), ("probe", 7)])

    async def test_chat_cannot_guess_session_tool_even_with_explicit_restriction(self):
        owner = await self.repo.get("chat", "chat")
        owner.approval_mode = "full"
        await self.repo.update(owner, owner.version)
        count = 0
        async def stream(messages, info):
            nonlocal count
            count += 1
            self.assertNotIn("session_only", {tool.name for tool in info.function_tools})
            if count == 1:
                yield {0:DeltaToolCall(name="session_only", json_args="{}", tool_call_id="blocked")}
            else:
                self.assertTrue(any(isinstance(part, RetryPromptPart) for message in messages for part in message.parts))
                yield "unavailable"
        result = await self.runner.runStream("chat", "chat", "synthetic", model=FunctionModel(stream_function=stream),
            allowed_tool_names=frozenset({"session_only"}))
        self.assertEqual(result, "unavailable")
        self.assertEqual(self.calls, [])

    async def test_disabled_tool_is_absent_from_search_and_cannot_be_called(self):
        count = 0
        async def stream(messages, info):
            nonlocal count
            count += 1
            self.assertNotIn("retired_probe", {tool.name for tool in info.function_tools})
            if count == 1:
                yield {0:DeltaToolCall(name="search_tools", json_args='{"queries":["retired_probe"]}', tool_call_id="search")}
            elif count == 2:
                for message in messages:
                    for part in message.parts:
                        if isinstance(part, ToolSearchReturnPart):
                            self.assertNotIn("retired_probe", str(part.content))
                yield {0:DeltaToolCall(name="retired_probe", json_args="{}", tool_call_id="guess")}
            else:
                yield "unavailable"
        await self.runner.runStream("session", "session", "synthetic", model=FunctionModel(stream_function=stream))
        self.assertEqual(self.calls, [])

    async def test_model_without_tool_support_gets_no_business_or_search_schema(self):
        from agent.providers.ModelConfig import ModelConfig
        config = ModelConfig(type="openai", base_url="https://invalid.example", api_key="synthetic", model="synthetic",
                             capabilities={"tools":False})
        self.runner._catalog = SimpleNamespace(resolve=lambda selection:SimpleNamespace(config=config),
                                               bind=lambda context:None)
        async def stream(messages, info):
            self.assertEqual(info.function_tools, [])
            yield "text only"
        for mode in ("chat", "session"):
            result = await self.runner.runStream(mode, mode, "synthetic", model=FunctionModel(stream_function=stream))
            self.assertEqual(result, "text only")
        self.assertEqual(self.calls, [])

    async def test_previous_discovery_does_not_override_a_new_restriction(self):
        count = 0
        async def discover(messages, info):
            nonlocal count
            count += 1
            if count == 1:
                yield {0:DeltaToolCall(name="search_tools", json_args='{"queries":["probe"]}', tool_call_id="search")}
            else:
                self.assertIn("probe", {tool.name for tool in info.function_tools})
                yield "done"
        await self.runner.runStream("session", "session", "first", model=FunctionModel(stream_function=discover))
        async def restricted(messages, info):
            self.assertNotIn("probe", {tool.name for tool in info.function_tools})
            yield "restricted"
        await self.runner.runStream("session", "session", "second", model=FunctionModel(stream_function=restricted), allowed_tool_names=frozenset())
        self.assertEqual(self.calls, [])


class McpFinalNamePolicyTest(unittest.IsolatedAsyncioTestCase):
    async def test_prefixed_name_is_used_for_policy_and_base_name_for_transport(self):
        wrapped = buildPydanticMcpToolsets([MCPServerConfig(id="local", transport="stdio", command="unused")])[0]
        callback = wrapped.wrapped.process_tool_call
        policy = PermissionPolicy(PermissionsConfig(deny=[Rule(tool="mcp__local_mutate", pattern="*")]))
        ctx = SimpleNamespace(deps=SimpleNamespace(permission_policy=policy, owner=SimpleNamespace(approval_mode="full")), tool_call_approved=False)
        call = AsyncMock(return_value="synthetic")
        with self.assertRaises(ToolFailed):
            await callback(ctx, call, "mutate", {})
        call.assert_not_awaited()
        ctx.deps.permission_policy = Mock()
        ctx.deps.permission_policy.decide.return_value = SimpleNamespace(action="allow")
        await callback(ctx, call, "mutate", {})
        self.assertEqual(ctx.deps.permission_policy.decide.call_args.args[0], "mcp__local_mutate")
        call.assert_awaited_once_with("mutate", {})
