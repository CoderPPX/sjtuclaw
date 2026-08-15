from __future__ import annotations

import json
import threading
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError
from agent.runtime.CapabilityPolicy import CapabilityPolicy
from agent.integrations.IntegrationRegistry import IntegrationManifest, IntegrationRegistry
from agent.tools.ToolRegistry import ToolRegistry
from agent.tools.WorkflowTools import RunWorkflowTool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_EXTERNAL_WRITE, SAFETY_READ_ONLY, ToolDefinition
from agent.workflows.Workflow import WorkflowAborted, WorkflowContext, WorkflowSpec
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from agent.workflows.WorkflowRunner import WorkflowRunner
from agent.workflows.ShuiyuanDeepSearchWorkflow import ShuiyuanDeepSearchWorkflow
from agent.workflows.WorkflowConfig import DeepSearchPolicy
from agent.workflows.RunStore import RunStore
from gateway.WorkflowRouter import createWorkflowRouter


class _Client:
    def search(self, query: str):
        return {"topics": [
            {"id": 1, "title": f"{query} one", "url": "https://forum/t/1"},
            {"id": 2, "title": f"{query} two", "url": "https://forum/t/2"},
        ]}

    def readTopic(self, topic_id: int):
        return {"post_stream": {"posts": [{
            "id": topic_id * 10, "post_number": 1, "username": "alice",
            "raw": f"evidence {topic_id}",
        }]}}

    def postUrl(self, topic_id: int, post_number: int):
        return f"https://forum/t/{topic_id}/{post_number}"


class _LLM:
    def chatDict(self, messages):
        prompt = messages[-1]["content"]
        if "拆成" in prompt:
            return '{"queries":["alpha", "beta", "gamma"]}'
        if "检查这些" in prompt:
            return '{"queries":[]}'
        return "## 总览\n有证据。"


class CapabilityPolicyTest(unittest.TestCase):
    def test_restricted_context_and_capability(self):
        read = ToolDefinition(
            "search_shuiyuan", safety_level=SAFETY_READ_ONLY,
            capabilities={"shuiyuan.read"}, contexts={"session", "chat"},
        )
        write = ToolDefinition(
            "reply_shuiyuan", safety_level=SAFETY_EXTERNAL_WRITE,
            capabilities={"shuiyuan.write"}, contexts={"session"},
        )
        policy = CapabilityPolicy("chat", frozenset({"shuiyuan.read"}))
        self.assertTrue(policy.allows(read))
        self.assertFalse(policy.allows(write))

    def test_integration_registry_activates_optional_manifest_once(self):
        registry = IntegrationRegistry(); tools = ToolRegistry(); calls = []
        registry.register(IntegrationManifest(
            name="demo", capabilities=frozenset({"demo.read"}),
            register_tools=lambda value: calls.append(value) or "ready",
        ))
        self.assertEqual(registry.activate("demo", tools), "ready")
        self.assertIsNone(registry.activate("demo", tools))
        self.assertEqual(len(calls), 1)

    def test_read_only_workflow_cannot_register_write_capability(self):
        with self.assertRaises(ValueError):
            WorkflowRegistry().register(WorkflowSpec(
                "unsafe", "unsafe", capabilities=frozenset({"shuiyuan.write"}),
                run=lambda value, ctx: value,
            ))

    def test_deepsearch_policy_clamps_config_and_validates_input(self):
        policy = DeepSearchPolicy.fromConfig({"max_queries": 999, "max_workers": 999})
        self.assertEqual(policy.max_queries, 5)
        self.assertEqual(policy.max_workers, 3)
        with self.assertRaises(ValueError):
            policy.validateText("x" * 1001, "question")


class WorkflowRunnerTest(unittest.TestCase):
    def test_events_and_abort(self):
        registry = WorkflowRegistry()
        seen = []
        def run(value, ctx):
            ctx.checkAborted()
            return value + 1
        registry.register(WorkflowSpec("inc", "increment", run=run))
        result = WorkflowRunner(registry).run("inc", 2, event_sink=seen.append)
        self.assertEqual(result, 3)
        self.assertEqual(seen[0]["type"], "run.started")
        self.assertEqual(seen[-1]["type"], "run.completed")
        event = threading.Event(); event.set()
        with self.assertRaises(WorkflowAborted):
            WorkflowRunner(registry).run("inc", 2, abort_event=event)

    def test_gateway_run_and_persist(self):
        registry = WorkflowRegistry()
        registry.register(WorkflowSpec("inc", "increment", run=lambda value, ctx: value["n"] + 1))
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(Path(tmp))
            app = FastAPI(); app.include_router(createWorkflowRouter(registry, store))
            client = TestClient(app)
            response = client.post("/workflows/run", json={"workflow_id": "inc", "input": {"n": 2}})
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["result"], 3)
            self.assertEqual(client.get(f"/workflows/runs/{payload['run_id']}").json()["status"], "completed")
            with client.stream("POST", "/workflows/run/stream", json={"workflow_id": "inc", "input": {"n": 2}}) as stream:
                body = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in stream.iter_bytes())
            self.assertIn('"type": "run.completed"', body)

    def test_generic_tool_rejects_write_workflow(self):
        registry = WorkflowRegistry()
        registry.register(WorkflowSpec(
            "write", "write", capabilities=frozenset({"shuiyuan.write"}),
            read_only=False,
            run=lambda value, ctx: value,
        ))
        result = RunWorkflowTool(registry).execute(ToolCall(
            tool_name="run_workflow", arguments={"workflow_id": "write", "input": {}},
        ))
        self.assertTrue(result.isError)
        self.assertIn("read-only", result.result)

    def test_gateway_rejects_write_workflow(self):
        registry = WorkflowRegistry()
        registry.register(WorkflowSpec(
            "write", "write", capabilities=frozenset({"shuiyuan.write"}),
            read_only=False, run=lambda value, ctx: value,
        ))
        with tempfile.TemporaryDirectory() as tmp:
            app = FastAPI(); app.include_router(createWorkflowRouter(registry, RunStore(Path(tmp))))
            response = TestClient(app).post(
                "/workflows/run",
                json={"workflow_id": "write", "input": {}},
            )
            self.assertEqual(response.status_code, 403)


class _DigestLLM:
    """Returns a full agent-digest JSON; also exercises the {q, angle} plan form."""

    def chatDict(self, messages):
        prompt = messages[-1]["content"]
        if "拆成" in prompt:
            return '{"queries":[{"q":"alpha","angle":"同义词"},{"q":"beta","angle":"缩写"}]}'
        if "论坛原始材料" in prompt:
            return json.dumps({
                "summary": "角度下的调研总结",
                "findings": ["发现一", "发现二"],
                "relevant_topics": [{"id": 1, "title": "t1", "url": "https://forum/t/1", "why": "相关"}],
                "followup_queries": ["gamma 新线索"],
            })
        return "## 总览\n有证据。"


class _PlanLLM:
    def __init__(self, payload: str) -> None:
        self._payload = payload

    def chatDict(self, messages):
        return self._payload


class _RetryClient:
    """Fails the first search with a 429, then succeeds."""

    def __init__(self) -> None:
        self._search_calls = 0

    def search(self, query):
        self._search_calls += 1
        if self._search_calls == 1:
            raise ShuiyuanApiError("Rate limited (429) - try later")
        return {"topics": [{"id": 1, "title": "t1", "url": "https://forum/t/1"}]}

    def readTopic(self, topic_id):
        return {"post_stream": {"posts": [{"id": topic_id * 10, "post_number": 1, "username": "a", "raw": "evidence"}]}}

    def postUrl(self, topic_id, post_number):
        return f"https://forum/t/{topic_id}/{post_number}"


class _FlakyReadClient(_Client):
    def readTopic(self, topic_id):
        if topic_id == 2:
            raise ShuiyuanApiError("Request failed: boom")
        return super().readTopic(topic_id)


class ShuiyuanDeepSearchWorkflowTest(unittest.TestCase):
    def _run(self, client, llm, config, input_data=None):
        workflow = ShuiyuanDeepSearchWorkflow(client, llm, config)
        registry = WorkflowRegistry(); registry.register(workflow.spec())
        events: list[dict] = []
        result = WorkflowRunner(registry).run(
            "shuiyuan_deepsearch", input_data or {"question": "test"}, event_sink=events.append,
        )
        return result, events

    def test_bounded_deduplicated_evidence(self):
        result, _ = self._run(_Client(), _LLM(), {
            "max_queries": 3, "max_topics_per_query": 2, "max_topics": 2,
            "max_rounds": 1, "max_workers": 2, "max_tool_calls": 8, "stagger_ms": 0,
        })
        self.assertEqual(result["workflow_id"], "shuiyuan_deepsearch")
        self.assertLessEqual(len(result["topics"]), 2)
        self.assertEqual(len(result["evidence"]), 2)
        self.assertTrue(result["read_only"])
        self.assertTrue(all(post["post_id"] > 0 for item in result["evidence"] for post in item["posts"]))
        self.assertIn("https://forum/t/1", result["report"])

    def test_agent_digests_feed_followup_round(self):
        result, _ = self._run(_Client(), _DigestLLM(), {
            "max_queries": 3, "max_topics_per_query": 2, "max_topics": 2,
            "max_rounds": 2, "max_workers": 2, "max_tool_calls": 12, "stagger_ms": 0,
        })
        self.assertEqual(result["queries"], ["alpha", "beta", "gamma 新线索"])
        self.assertEqual(len(result["agents"]), 3)
        self.assertEqual(result["agents"][0]["summary"], "角度下的调研总结")
        self.assertEqual(result["agents"][0]["findings"], ["发现一", "发现二"])
        self.assertEqual(result["agents"][0]["followup_queries"], ["gamma 新线索"])
        self.assertEqual(result["followup_queries"], ["gamma 新线索"])
        self.assertEqual(len(result["evidence"]), 2)

    def test_rate_limit_is_retried(self):
        client = _RetryClient()
        with patch.object(ShuiyuanDeepSearchWorkflow, "_sleep", return_value=None):
            result, events = self._run(client, _LLM(), {
                "max_queries": 1, "max_topics_per_query": 1, "max_topics": 1,
                "max_rounds": 1, "max_workers": 1, "max_tool_calls": 4,
                "stagger_ms": 0, "agents_per_round": 1,
            })
        self.assertEqual(client._search_calls, 2)
        self.assertIn("https://forum/t/1", result["report"])
        self.assertTrue(any(e.get("stage") == "retry" for e in events))

    def test_plan_accepts_string_list_and_objects(self):
        config = {"max_tool_calls": 8, "stagger_ms": 0}
        workflow = ShuiyuanDeepSearchWorkflow(_Client(), _PlanLLM('{"queries":["x","y"]}'), config)
        self.assertEqual(
            workflow._plan("问题"),
            [{"q": "x", "angle": "多角度"}, {"q": "y", "angle": "多角度"}],
        )
        workflow = ShuiyuanDeepSearchWorkflow(
            _Client(), _PlanLLM('{"queries":[{"q":"x","angle":"同义词"}]}'), config,
        )
        self.assertEqual(workflow._plan("问题"), [{"q": "x", "angle": "同义词"}])
        # A misbehaving planner falls back to the raw question.
        workflow = ShuiyuanDeepSearchWorkflow(_Client(), _PlanLLM("not json"), config)
        self.assertEqual(workflow._plan("问题"), [{"q": "问题", "angle": "原始话题"}])

    def test_read_failure_is_best_effort(self):
        result, events = self._run(_FlakyReadClient(), _LLM(), {
            "max_queries": 1, "max_topics_per_query": 2, "max_topics": 2,
            "max_rounds": 1, "max_workers": 1, "max_tool_calls": 4, "stagger_ms": 0,
        }, input_data={"question": "test", "queries": ["q1"]})
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["evidence"][0]["topic_id"], 1)
        self.assertTrue(any(e.get("stage") == "read-error" for e in events))


if __name__ == "__main__":
    unittest.main()
