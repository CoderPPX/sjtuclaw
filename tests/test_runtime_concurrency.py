"""Controlled interleavings on real native runtime; all data and models are synthetic."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import StrictInt
from pydantic_ai import RunContext
from agent.runtime.RunDeps import PydanticRunDeps, approvalMode
from pydantic_ai.messages import (ModelRequest, ModelResponse, UserPromptPart, ToolCallPart,
                                  ToolReturnPart, RetryPromptPart, TextPart)
from pydantic_ai.models.function import FunctionModel, DeltaThinkingPart, DeltaToolCall
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset

from agent.conversations.Conversation import ConversationRecord
from agent.conversations.ConversationService import ConversationService
from agent.conversations.HistoryCodec import historyToMessages, historyToJson
from agent.runtime.IntegrationClients import IntegrationClients
from agent.runtime.RunRegistry import OwnerBusyError
from agent.runtime.StreamEvents import RunRetryEvent
from agent.context.RuntimeConfig import RuntimeConfig, RuntimeConfigError
from agent.workflows.Workflow import WorkflowSpec
from agent.workflows.WorkflowRegistry import WorkflowRegistry
from tests import test_native_runtime as native_fixture
from tests.test_native_runtime import modelCalling


class RuntimeConcurrencyTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = native_fixture.NativeRunnerTest.asyncSetUp
    asyncTearDown = native_fixture.NativeRunnerTest.asyncTearDown
    runner = native_fixture.NativeRunnerTest.runner

    async def test_read_tools_execute_concurrently_and_keep_results_paired(self) -> None:
        tools=FunctionToolset();started=[];both=asyncio.Event()
        @tools.tool_plain(metadata={'modes':['chat','session']})
        async def probe(value:int)->str:
            started.append(value)
            if len(started)==2:both.set()
            await asyncio.wait_for(both.wait(),2)
            return f'evidence-{value}'
        async def stream(messages,info):
            if any(isinstance(p,ToolReturnPart) for m in messages for p in m.parts):
                yield 'finished'
            else:
                yield {i:DeltaToolCall(name='probe',json_args=json.dumps({'value':i}),tool_call_id=f'probe-{i}') for i in (0,1)}
        result=await self.runner(extra_toolsets=[tools]).runStream('chat','chat','parallel',model=FunctionModel(stream_function=stream))
        self.assertEqual(result,'finished')
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        returned={r['tool_call_id']:r['result'] for r in rows if r['type']=='tool_result'}
        self.assertIn('evidence-0',returned['probe-0']);self.assertIn('evidence-1',returned['probe-1'])

    async def test_retry_defaults_recover_without_fake_tool_errors(self) -> None:
        calls=0;events=[]
        async def stream(messages,info):
            nonlocal calls
            calls+=1
            if calls<3:yield {0:DeltaThinkingPart(content='Synthetic thinking')}
            else:yield 'recovered'
        self.assertEqual(await self.runner().runStream('chat','chat','question',events.append,model=FunctionModel(stream_function=stream)),'recovered')
        saved=await self.repo.get('chat','chat')
        self.assertEqual(calls,3)
        self.assertEqual(len([e for e in events if isinstance(e,RunRetryEvent)]),2)
        self.assertTrue(any(isinstance(p,RetryPromptPart) for m in saved.history for p in m.parts))
        self.assertFalse(any(r['type']=='tool_result' for r in historyToMessages(saved.history)))
        with sqlite3.connect(self.root/'db.sqlite') as db:
            usage=json.loads(db.execute('SELECT usage_json FROM runs').fetchone()[0])
        self.assertEqual(len(usage['diagnostics']['responses']),3)
        self.assertNotIn('Synthetic thinking',json.dumps(usage))

    async def test_retry_snapshot_is_independent_between_owners(self) -> None:
        await self.repo.create(ConversationRecord(owner_type='chat',owner_id='other',title='Other'))
        config=SimpleNamespace(maxRetries=3,agentRunTimeoutSeconds=0)
        runner=self.runner(runtime_config=config)
        entered=asyncio.Event();release=asyncio.Event();calls_a=0;calls_b=0
        async def stream_a(messages,info):
            nonlocal calls_a
            calls_a+=1
            if calls_a==1:entered.set();await release.wait()
            if calls_a<3:yield {0:DeltaThinkingPart(content='A')}
            else:yield 'A recovered'
        async def stream_b(messages,info):
            nonlocal calls_b
            calls_b+=1;yield {0:DeltaThinkingPart(content='B')}
        task=asyncio.create_task(runner.runStream('chat','chat','A',model=FunctionModel(stream_function=stream_a)))
        await asyncio.wait_for(entered.wait(),2);config.maxRetries=0
        with self.assertRaises(Exception) as failure:
            await runner.runStream('chat','other','B',model=FunctionModel(stream_function=stream_b))
        self.assertEqual(failure.exception.ui_descriptor['code'],'errors.modelNoOutput')
        release.set();self.assertEqual(await task,'A recovered')
        self.assertEqual((calls_a,calls_b),(3,1))

    async def test_tool_retry_budget_never_executes_invalid_arguments(self) -> None:
        tools=FunctionToolset();executed=[];calls=0
        @tools.tool_plain(metadata={'modes':['chat','session']})
        def probe(value:StrictInt)->str:
            executed.append(value);return 'checked'
        async def stream(messages,info):
            nonlocal calls
            calls+=1;yield {0:DeltaToolCall(name='probe',json_args='{"value":"bad"}',tool_call_id=f'bad-{calls}')}
        with self.assertRaises(Exception) as failure:
            await self.runner(extra_toolsets=[tools]).runStream('chat','chat','bad arguments',model=FunctionModel(stream_function=stream))
        self.assertEqual((calls,executed),(4,[]))
        self.assertEqual(failure.exception.ui_descriptor['code'],'errors.toolRetryLimit')

    async def test_timeout_commits_input_and_terminal_status(self) -> None:
        runner=self.runner(runtime_config=SimpleNamespace(agentRunTimeoutSeconds=1))
        async def stream(messages,info):
            await asyncio.Event().wait();yield 'never'
        with self.assertRaises(TimeoutError):
            await runner.runStream('chat','chat','timed out input',model=FunctionModel(stream_function=stream))
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        self.assertEqual([r['content'] for r in rows if r['type']=='user'],['timed out input'])
        self.assertEqual(rows[-1]['ui_message']['code'],'errors.timeout')
        with sqlite3.connect(self.root/'db.sqlite') as db:
            self.assertEqual(db.execute('SELECT status FROM runs').fetchone()[0],'failed')
        self.assertFalse(runner.isBusy('chat','chat'))

    async def test_metadata_changes_during_history_commit_preserve_both(self) -> None:
        runner=self.runner();entered=asyncio.Event();release=asyncio.Event()
        original=self.repo.commitHistory
        async def delayed(*args,**kwargs):
            entered.set();await release.wait();return await original(*args,**kwargs)
        self.repo.commitHistory=delayed
        task=asyncio.create_task(runner.runStream('chat','chat','save',model=TestModel(call_tools=[],custom_output_text='saved')))
        await asyncio.wait_for(entered.wait(),2)
        for title in ('first','second'):
            await self.repo.updateMetadata('chat','chat',title=title)
            await asyncio.to_thread(self.repo.setApprovalModeSync,'chat','chat','full')
        release.set();self.assertEqual(await task,'saved')
        record=await self.repo.get('chat','chat')
        self.assertEqual((record.title,record.approval_mode),('second','full'))
        self.assertEqual(historyToMessages(record.history)[-1]['content'],'saved')

    async def test_delete_and_start_are_one_lifecycle_boundary(self) -> None:
        runner=self.runner();entered=asyncio.Event();release=asyncio.Event()
        original=self.repo.delete
        async def delayed(*args):
            entered.set();await release.wait();return await original(*args)
        self.repo.delete=delayed
        deletion=asyncio.create_task(runner.deleteOwner(ConversationService(self.repo,'chat'),'chat'))
        await asyncio.wait_for(entered.wait(),2)
        with self.assertRaises(OwnerBusyError):
            await runner.runStream('chat','chat','must not run',model=TestModel())
        release.set();self.assertTrue(await deletion)
        self.assertIsNone(await self.repo.get('chat','chat'))

    async def test_load_is_inside_execution_lease(self) -> None:
        runner=self.runner();entered=asyncio.Event();release=asyncio.Event()
        original=runner._load
        async def delayed(*args):
            value=await original(*args);entered.set();await release.wait();return value
        runner._load=delayed
        task=asyncio.create_task(runner.runStream('chat','chat','first',model=TestModel(call_tools=[],custom_output_text='first done')))
        await asyncio.wait_for(entered.wait(),2)
        with self.assertRaises(OwnerBusyError):
            await runner.runStream('chat','chat','second',model=TestModel())
        release.set();await task
        self.assertEqual([r['content'] for r in historyToMessages((await self.repo.get('chat','chat')).history) if r['type']=='user'],['first'])

    async def test_cancel_unregistered_handle_does_not_cancel_active_owner(self) -> None:
        runner=self.runner();entered=asyncio.Event();release=asyncio.Event()
        async def stream(messages,info):
            entered.set();await release.wait();yield 'other survived'
        running=asyncio.create_task(runner.runStream('chat','chat','existing',model=FunctionModel(stream_function=stream)))
        await asyncio.wait_for(entered.wait(),2)
        unused=runner.createRun('chat','chat')
        unused.task=asyncio.create_task(asyncio.Event().wait())
        runner.cancelHandle(unused)
        await asyncio.gather(unused.task,return_exceptions=True)
        self.assertFalse(runner._runs.getOwner(unused.owner).cancellation_token.cancelled)
        self.assertFalse(await runner.abortAndWait('chat','chat',run_id=unused.run_id))
        release.set();self.assertEqual(await running,'other survived')

    async def test_cancel_workflow_reaches_cooperative_worker(self) -> None:
        started=threading.Event();stopped=threading.Event();completed=[]
        def work(payload,ctx):
            started.set();ctx.abort_event.wait(2)
            try:ctx.checkAborted();completed.append(True)
            finally:stopped.set()
            return 'done'
        registry=WorkflowRegistry();registry.register(WorkflowSpec(workflow_id='probe',description='test',run=work))
        runner=self.runner(workflow_registry=registry)
        task=asyncio.create_task(runner.runStream('chat','chat','workflow',model=modelCalling('run_workflow',{'workflow_id':'probe','input':{}})))
        self.assertTrue(await asyncio.to_thread(started.wait,2))
        self.assertTrue(await runner.abortAndWait('chat','chat'))
        await task
        self.assertTrue(stopped.is_set());self.assertEqual(completed,[])

    async def test_cancelled_deferred_batch_can_continue_without_new_questions(self) -> None:
        runner=self.runner();waiting=asyncio.Event();events=[]
        def event(value):
            events.append(value)
            if type(value).__name__=='AskUserRequiredEvent':waiting.set()
        async def stream(messages,info):
            yield {i:DeltaToolCall(name='ask_user',json_args=json.dumps({'question':f'Q{i}'}),tool_call_id=f'ask-{i}') for i in range(2)}
        task=asyncio.create_task(runner.runStream('chat','chat','ask two',event,model=FunctionModel(stream_function=stream)))
        await asyncio.wait_for(waiting.wait(),2)
        self.assertTrue(await runner.abortAndWait('chat','chat'));await task
        self.assertEqual(len([e for e in events if type(e).__name__=='AskUserRequiredEvent']),1)
        self.assertEqual(await runner.runStream('chat','chat','continue',model=TestModel(call_tools=[],custom_output_text='continued')),'continued')

    async def test_synthesized_return_keeps_original_run_in_projection(self) -> None:
        old={'run_id':'old','started_at':'2026-10-19T00:00:00Z','status':'cancelled','duration_ms':1}
        self.chat.history=[ModelRequest(parts=[UserPromptPart(content='old input')],metadata={'run_activity':old}),
            ModelResponse(parts=[ToolCallPart(tool_name='probe',args={},tool_call_id='old-call')],state='interrupted',metadata={'run_activity':old})]
        await self.repo.update(self.chat,0)
        await self.runner().runStream('chat','chat','continue',model=TestModel(call_tools=[],custom_output_text='answer'))
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        returned=next(r for r in rows if r['type']=='tool_result')
        self.assertEqual(returned['run_id'],'old');self.assertEqual(returned['run']['status'],'cancelled')

    async def test_parallel_tool_permissions_are_scoped_to_each_call(self) -> None:
        tools=FunctionToolset();started=[];both=asyncio.Event();observed=[]
        @tools.tool(metadata={'modes':['chat','session']})
        async def probe(ctx:RunContext[PydanticRunDeps],value:int)->str:
            started.append(value)
            if len(started)==2:both.set()
            await asyncio.wait_for(both.wait(),2)
            observed.append(approvalMode(ctx.deps))
            return 'checked'
        reads=0;original=self.repo.get
        async def mode_snapshot(*args):
            nonlocal reads
            reads+=1;number=reads
            value=await original(*args)
            if value is not None and number in (2,3):
                value.approval_mode='full' if number==2 else 'plan'
            return value
        self.repo.get=mode_snapshot
        async def stream(messages,info):
            if any(isinstance(p,ToolReturnPart) for m in messages for p in m.parts):yield 'done'
            else:yield {i:DeltaToolCall(name='probe',json_args=json.dumps({'value':i}),tool_call_id=f'permission-{i}') for i in (0,1)}
        self.assertEqual(await self.runner(extra_toolsets=[tools]).runStream('chat','chat','parallel permissions',model=FunctionModel(stream_function=stream)),'done')
        self.assertEqual(set(observed),{'full','plan'})
        self.assertEqual((await original('chat','chat')).approval_mode,'ask')

    async def test_schema_v2_upgrade_preserves_history_and_is_idempotent(self) -> None:
        self.chat.history=[ModelRequest(parts=[UserPromptPart(content='synthetic old record')]),ModelResponse(parts=[TextPart(content='old answer')])]
        await self.repo.update(self.chat,0)
        before=historyToJson((await self.repo.get('chat','chat')).history)
        with sqlite3.connect(self.root/'db.sqlite') as db:
            db.execute('ALTER TABLE conversations DROP COLUMN history_revision')
            db.execute("UPDATE schema_meta SET value='2' WHERE key='version'")
        await self.repo.initialize();await self.repo.initialize()
        after=await self.repo.get('chat','chat')
        self.assertEqual(historyToJson(after.history),before);self.assertEqual(after.history_revision,0)
        with sqlite3.connect(self.root/'db.sqlite') as db:
            self.assertEqual(db.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0],'3')

    async def test_history_and_run_commit_roll_back_together(self) -> None:
        before=await self.repo.get('chat','chat')
        before.history=[ModelRequest(parts=[UserPromptPart(content='must roll back')])]
        with self.assertRaises(Exception):
            await self.repo.commitHistory(before,before.history_revision,run_id='nonexistent',status='completed')
        after=await self.repo.get('chat','chat')
        self.assertEqual(after.history,[]);self.assertEqual(after.history_revision,0)


class RuntimePolicyTest(unittest.TestCase):
    def test_retry_validation(self) -> None:
        for value in (0,3,10):
            RuntimeConfig.validate({'max_retries':value})
        for value in (-1,True,1.5,'3'):
            with self.assertRaises(RuntimeConfigError):RuntimeConfig.validate({'max_retries':value})
        config=object.__new__(RuntimeConfig);config._apply({})
        self.assertEqual(config.maxRetries,3)

    def test_retired_client_stays_open_until_last_run_releases(self) -> None:
        closed=threading.Event()
        old=SimpleNamespace(close=closed.set);new=object();pool=IntegrationClients(jcourse=old)
        with pool.acquire() as held:
            pool.replace(jcourse=new)
            self.assertIs(held['jcourse'],old);self.assertFalse(closed.is_set())
            with pool.acquire() as latest:self.assertIs(latest['jcourse'],new)
        self.assertTrue(closed.wait(2))

    def test_httpx_and_native_provider_httpx2_errors_share_public_codes(self) -> None:
        import httpx
        import httpx2
        from agent.UserMessages import errorDescriptor
        for error in (httpx.ReadTimeout('synthetic'),httpx2.ReadTimeout('synthetic')):
            self.assertEqual(errorDescriptor(error)['code'],'errors.timeout')
        for error in (httpx.ConnectError('synthetic'),httpx2.ConnectError('synthetic')):
            self.assertEqual(errorDescriptor(error)['code'],'errors.connectionUnavailable')

    def test_reused_tool_ids_pair_with_the_preceding_call_not_a_future_run(self) -> None:
        history=[]
        for run_id in ('first','second'):
            run={'run_id':run_id,'started_at':'2026-10-19T00:00:00Z','status':'completed','duration_ms':1}
            history.extend([
                ModelResponse(parts=[ToolCallPart(tool_name='probe',args={},tool_call_id='reused')],metadata={'run_activity':run}),
                ModelRequest(parts=[ToolReturnPart(tool_name='probe',content=run_id,tool_call_id='reused')],metadata={'run_activity':run})])
        rows=[r for r in historyToMessages(history) if r['type']=='tool_result']
        self.assertEqual([(r['content'],r['run_id']) for r in rows],[('first','first'),('second','second')])
