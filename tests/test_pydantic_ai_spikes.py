"""Phase 1 PydanticAI API spikes.

The test uses the active global Python installation; no virtualenv is required.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import unittest

try:
    from pydantic_ai import (
        Agent,
        AgentRunResultEvent,
        CancellationToken,
        DeferredToolRequests,
        DeferredToolResults,
        FunctionToolCallEvent,
        FunctionToolResultEvent,
        ModelMessagesTypeAdapter,
        PartDeltaEvent,
        RunCancelled,
        TextPartDelta,
        ToolCallPart,
        ModelResponse,
        TextPart,
    )
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.openai import OpenAIProvider
    from pydantic_ai.providers.anthropic import AnthropicProvider
    from agent.providers.ProxyEnvironment import httpClientOptions
    import httpx2
    import httpx
    from pydantic_ai.toolsets import FunctionToolset
except ImportError:  # pragma: no cover - depends on the active interpreter
    PYDANTIC_AI_AVAILABLE = False
else:
    PYDANTIC_AI_AVAILABLE = True


@unittest.skipUnless(
    PYDANTIC_AI_AVAILABLE,
    "install pydantic-ai-slim in the active interpreter to run Phase 1 spikes",
)
class PydanticAiApiSpikeTest(unittest.IsolatedAsyncioTestCase):
    async def test_stream_events_expose_text_and_final_result(self) -> None:
        agent = Agent(TestModel(custom_output_text="hello"))
        names: list[str] = []
        deltas: list[str] = []
        final: list[str] = []

        async with agent.run_stream_events("say hello") as events:
            async for event in events:
                names.append(type(event).__name__)
                if isinstance(event, PartDeltaEvent) and isinstance(
                    event.delta, TextPartDelta
                ):
                    deltas.append(event.delta.content_delta)
                if isinstance(event, AgentRunResultEvent):
                    final.append(str(event.result.output))

        self.assertIn("PartDeltaEvent", names)
        self.assertIn("AgentRunResultEvent", names)
        self.assertEqual("".join(deltas), "hello")
        self.assertEqual(final, ["hello"])

    async def test_function_model_and_tool_events(self) -> None:
        toolset = FunctionToolset()

        @toolset.tool_plain
        def echo(value: str) -> str:
            return value

        agent = Agent(
            TestModel(call_tools=["echo"]),
            toolsets=[toolset],
        )
        event_names: list[str] = []

        async def handle_events(_ctx, events):
            async for event in events:
                event_names.append(type(event).__name__)

        await agent.run("use echo", event_stream_handler=handle_events)

        self.assertIn("FunctionToolCallEvent", event_names)
        self.assertIn("FunctionToolResultEvent", event_names)
        self.assertIn("FinalResultEvent", event_names)

    async def test_sequential_tool_execution_is_available(self) -> None:
        order: list[str] = []
        calls = 0

        def model_function(messages, _info):
            nonlocal calls
            calls += 1
            if calls == 1:
                return ModelResponse(
                    parts=[
                        ToolCallPart("first", {}),
                        ToolCallPart("second", {}),
                    ]
                )
            return ModelResponse(parts=[TextPart("done")])

        toolset = FunctionToolset()

        @toolset.tool_plain
        def first() -> str:
            order.append("first")
            return "first-result"

        @toolset.tool_plain
        def second() -> str:
            order.append("second")
            return "second-result"

        agent = Agent(FunctionModel(model_function), toolsets=[toolset])
        with agent.parallel_tool_call_execution_mode("sequential"):
            result = await agent.run("run both tools")

        self.assertEqual(result.output, "done")
        self.assertEqual(order, ["first", "second"])

    async def test_cancellation_returns_resumable_history(self) -> None:
        started = asyncio.Event()
        token = CancellationToken()

        agent = Agent(TestModel(call_tools=["slow_tool"]))

        @agent.tool_plain
        async def slow_tool() -> str:
            started.set()
            await asyncio.sleep(30)
            return "unreachable"

        task = asyncio.create_task(
            agent.run("wait", cancellation_token=token)
        )
        await asyncio.wait_for(started.wait(), timeout=2)
        token.cancel()

        with self.assertRaises(RunCancelled) as raised:
            await task
        history = raised.exception.all_messages()
        encoded = ModelMessagesTypeAdapter.dump_json(history)
        restored = ModelMessagesTypeAdapter.validate_json(encoded)
        self.assertGreaterEqual(len(restored), 2)

    async def test_deferred_approval_round_trip(self) -> None:
        toolset = FunctionToolset()

        @toolset.tool_plain(requires_approval=True)
        def protected(path: str) -> str:
            return path

        agent = Agent(
            TestModel(call_tools=["protected"]),
            toolsets=[toolset],
            output_type=[str, DeferredToolRequests],
        )
        paused = await agent.run("use protected")
        self.assertIsInstance(paused.output, DeferredToolRequests)
        request = paused.output.approvals[0]

        resumed = await agent.run(
            message_history=paused.all_messages(),
            deferred_tool_results=DeferredToolResults(
                approvals={request.tool_call_id: True}
            ),
        )
        self.assertEqual(resumed.output, '{"protected":"a"}')

    async def test_custom_openai_and_anthropic_provider_construction(self) -> None:
        async with httpx2.AsyncClient(**httpClientOptions(asynchronous=True, library=httpx2)) as http_client, httpx.AsyncClient(**httpClientOptions(asynchronous=True)) as anthropic_http_client:
            openai_model = OpenAIChatModel(
                "model-a",
                provider=OpenAIProvider(
                    base_url="https://openai.example.invalid/v1",
                    api_key="configured-key",
                    http_client=http_client,
                ),
            )
            anthropic_model = AnthropicModel(
                "model-b",
                provider=AnthropicProvider(
                    base_url="https://anthropic.example.invalid",
                    api_key="configured-key",
                    http_client=anthropic_http_client,
                ),
            )
        self.assertEqual(openai_model.model_name, "model-a")
        self.assertEqual(anthropic_model.model_name, "model-b")


if __name__ == "__main__":
    unittest.main(verbosity=2)
