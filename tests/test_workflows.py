from __future__ import annotations

import threading
import tempfile
from pathlib import Path
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.runtime.CapabilityPolicy import CapabilityPolicy
from agent.integrations.IntegrationRegistry import IntegrationManifest, IntegrationRegistry
from agent.tools.ToolRegistry import ToolRegistry
from agent.tools.WorkflowTools import RunWorkflowTool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, SAFETY_WRITE, ToolDefinition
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
            "reply_shuiyuan", safety_level=SAFETY_WRITE,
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


class ShuiyuanDeepSearchWorkflowTest(unittest.TestCase):
    def test_bounded_deduplicated_evidence(self):
        workflow = ShuiyuanDeepSearchWorkflow(_Client(), _LLM(), {
            "max_queries": 3, "max_topics_per_query": 2, "max_topics": 2,
            "max_rounds": 1, "max_workers": 2, "max_tool_calls": 8,
        })
        registry = WorkflowRegistry(); registry.register(workflow.spec())
        result = WorkflowRunner(registry).run("shuiyuan_deepsearch", {"question": "test"})
        self.assertEqual(result["workflow_id"], "shuiyuan_deepsearch")
        self.assertLessEqual(len(result["topics"]), 2)
        self.assertEqual(len(result["evidence"]), 2)
        self.assertTrue(result["read_only"])
        self.assertTrue(all(post["post_id"] > 0 for item in result["evidence"] for post in item["posts"]))
        self.assertIn("https://forum/t/1", result["report"])


if __name__ == "__main__":
    unittest.main()
