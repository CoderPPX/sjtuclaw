"""Production behavior against native history, a temporary DB and simulated models."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pydantic_ai import ApprovalRequired, ToolReturn
from pydantic_ai.messages import (
    ModelRequest, ModelResponse, SystemPromptPart, TextPart, ToolCallPart,
    ToolReturnPart, UserPromptPart, ToolAvailabilityDeltaPart,
)
from pydantic_ai.models.function import FunctionModel, DeltaToolCall
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionPolicy import PermissionPolicy
from agent.approval.PermissionRules import PermissionRules
from agent.approval.PermissionsConfig import PermissionsConfig
from agent.context.CompactionManager import CompactionManager
from agent.context.TurnWindow import conversationTurnSpans
from agent.context.TokenEstimator import TokenEstimator
from agent.conversations.Conversation import ConversationRecord
from agent.conversations.ConversationRepository import ConversationRepository
from agent.conversations.ConversationService import ConversationService
from agent.conversations.HistoryCodec import historyToJson, historyToMessages
from agent.runtime.ConversationRunner import PydanticConversationRunner
from agent.runtime.RunRegistry import OwnerBusyError, WorkspaceBusyError
from agent.runtime.StreamEvents import ApprovalRequiredEvent, AskUserRequiredEvent, AssistantDoneEvent, AssistantDeltaEvent, ImageEvent
from agent.tools.AsyncWorkspaceToolset import buildAsyncWorkspaceToolset
from agent.tools.AsyncInteractionToolset import buildAsyncInteractionToolset
from agent.workspace.WorkspaceManager import WorkspaceManager


def scaffold(owner, include_skills=True):
    return [ModelRequest(parts=[SystemPromptPart(content='Test instructions')]), *owner.history[owner.compacted_up_to:]]


def modelCalling(name, arguments):
    async def stream(messages, info):
        names = {tool.name for tool in info.function_tools}
        if name not in names and "search_tools" in names:
            yield {0: DeltaToolCall(name="search_tools", json_args=json.dumps({"queries":[name]}), tool_call_id="find-1")}
            return
        if any(getattr(part, "tool_name", None) == name and
               (isinstance(part, ToolReturnPart) or part.part_kind == 'retry-prompt')
               for message in messages for part in message.parts):
            yield 'done'
        else:
            yield {0: DeltaToolCall(name=name, json_args=json.dumps(arguments), tool_call_id='call-1')}
    return FunctionModel(stream_function=stream)


class NativeRunnerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = ConversationRepository(self.root/'db.sqlite')
        await self.repo.initialize()
        self.chat = ConversationRecord(owner_type='chat', owner_id='chat', title='Chat')
        self.session = ConversationRecord(owner_type='session', owner_id='session', title='Session', workspace_path=str(self.root))
        await self.repo.create(self.chat)
        await self.repo.create(self.session)
        self.ctx = SimpleNamespace(build=scaffold, presentNewAttachments=lambda owner: None,
                                   boundToolResults=lambda history: history, validateImage=lambda data, mime: None)
        self.broker = InteractionBroker()

    async def asyncTearDown(self):
        self.tmp.cleanup()

    def runner(self, **kwargs):
        return PydanticConversationRunner(context_builder=self.ctx, repository=self.repo, interaction_broker=self.broker, **kwargs)

    async def test_pdf_input_is_native_and_not_reinjected(self):
        from pydantic_ai import BinaryContent
        from agent.conversations.HistoryCodec import userPromptTextAndIds
        attachment = SimpleNamespace(attachment_id="pdf", filename="scan.pdf", mime_type="application/pdf")
        service = SimpleNamespace(list=lambda owner: [attachment], loadContent=lambda owner, aid: b"%PDF-1.7\nsynthetic")
        runner = self.runner(attachment_service=service)
        prompt = await runner._promptWithAttachments(self.chat, "read this", False)
        self.assertIsInstance(prompt[1], BinaryContent)
        self.assertEqual(prompt[1].media_type, "application/pdf")
        self.assertEqual(userPromptTextAndIds(prompt), ("read this", ["pdf"]))
        self.chat.history = [ModelRequest(parts=[UserPromptPart(content=prompt)])]
        self.assertEqual(await runner._promptWithAttachments(self.chat, "next", False), "next")

    async def test_invalid_pdf_is_not_silently_dropped(self):
        attachment = SimpleNamespace(attachment_id="pdf", filename="bad.pdf", mime_type="application/octet-stream")
        service = SimpleNamespace(list=lambda owner: [attachment], loadContent=lambda owner, aid: b"not a PDF")
        with self.assertRaisesRegex(ValueError, "Invalid PDF"):
            await self.runner(attachment_service=service)._promptWithAttachments(self.chat, "read", True)

    async def test_run_presentation_is_persisted_for_chat_and_session(self):
        from agent.runtime.StreamEvents import RunActivityEvent
        for owner_type in ("chat", "session"):
            events = []
            await self.runner().runStream(owner_type, owner_type, "question",
                model=TestModel(call_tools=[], custom_output_text="final answer"), on_event=events.append)
            record = await self.repo.get(owner_type, owner_type)
            rows = historyToMessages(record.history)
            answer = rows[-1]
            self.assertEqual(answer["content"], "final answer")
            self.assertEqual(answer["phase"], "final")
            self.assertEqual(answer["run"]["status"], "completed")
            self.assertGreaterEqual(answer["run"]["duration_ms"], 0)
            self.assertTrue(answer["run"]["started_at"])
            lifecycle = [event for event in events if isinstance(event, RunActivityEvent)]
            self.assertEqual(lifecycle[0].phase, "start")
            self.assertEqual(lifecycle[-1].phase, "end")
            self.assertEqual(lifecycle[-1].run_id, answer["run_id"])

    async def test_intermediate_text_and_tools_share_a_run_but_final_is_separate(self):
        tools = FunctionToolset()
        @tools.tool_plain(metadata={"modes":["chat","session"]})
        def probe() -> str:
            return "checked"
        async def stream(messages, info):
            if "probe" not in {tool.name for tool in info.function_tools}:
                yield {0: DeltaToolCall(name="search_tools", json_args='{"queries":["probe"]}', tool_call_id="find-probe")}
                return
            if any(isinstance(part, ToolReturnPart) and part.tool_name == "probe"
                   for message in messages for part in message.parts):
                yield "Final result"
            else:
                yield "Checking environment"
                yield {0: DeltaToolCall(name="probe", json_args="{}", tool_call_id="probe-1")}
        for owner_type in ("chat", "session"):
            await self.runner(extra_toolsets=[tools]).runStream(owner_type, owner_type, "check",
                model=FunctionModel(stream_function=stream))
            rows = historyToMessages((await self.repo.get(owner_type, owner_type)).history)
            texts = [row for row in rows if row["type"] == "assistant"]
            self.assertEqual([(row["content"], row["phase"]) for row in texts],
                             [("Checking environment", "process"), ("Final result", "final")])
            self.assertEqual(len({row["run_id"] for row in rows}), 1)
            self.assertTrue(any(row["type"] == "tool_result" for row in rows))

    async def test_native_turn_is_persisted_and_reloaded(self):
        runner = self.runner()
        for prompt in ('one', 'two'):
            self.assertEqual(await runner.runStream('chat', 'chat', prompt, model=TestModel(call_tools=[], custom_output_text='answer')), 'answer')
        rows = historyToMessages((await self.repo.get('chat','chat')).history)
        self.assertEqual([r['content'] for r in rows if r['type']=='user'], ['one','two'])
        self.assertEqual(len(rows),4)
        self.assertFalse(runner.isBusy('chat','chat'))

    async def test_native_capability_parts_survive_next_run(self):
        self.chat.history = [ModelRequest(parts=[UserPromptPart(content='old')]),
            ModelResponse(parts=[TextPart(content='answer')]),
            ModelRequest(parts=[ToolAvailabilityDeltaPart(tools_added=['campus_tool'])])]
        await self.repo.update(self.chat, 0)
        before = historyToJson(self.chat.history)
        await self.runner().runStream('chat','chat','next',model=TestModel(call_tools=[], custom_output_text='new'))
        record=await self.repo.get('chat','chat')
        self.assertEqual(historyToJson(record.history[:3]),before)
        self.assertNotIn('campus_tool',str(historyToMessages(record.history)))

    async def test_model_failure_persists_error_without_text_sentinel(self):
        async def stream(messages, info):
            raise RuntimeError('provider failed')
            yield ''
        runner=self.runner()
        with self.assertRaisesRegex(RuntimeError,'provider failed'):
            await runner.runStream('chat','chat','request',model=FunctionModel(stream_function=stream))
        record=await self.repo.get('chat','chat')
        self.assertEqual([m['type'] for m in historyToMessages(record.history)],['user','error'])
        self.assertTrue(record.history[-1].metadata['error'])
        self.assertEqual(record.history[-1].metadata['run_activity']['status'], 'failed')
        self.assertFalse(runner.isBusy('chat','chat'))

    async def test_preparation_failure_releases_run_and_records_input(self):
        self.ctx.build=lambda *args,**kwargs: (_ for _ in ()).throw(ValueError('bad context'))
        runner=self.runner()
        with self.assertRaisesRegex(ValueError,'bad context'):
            await runner.runStream('chat','chat','request',model=TestModel())
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        self.assertEqual(rows[0]['content'],'request')
        self.assertEqual(rows[-1]['type'],'error')
        self.assertFalse(runner.isBusy('chat','chat'))

    async def test_title_and_permission_update_during_run_are_preserved(self):
        def event(ev):
            if isinstance(ev,AssistantDeltaEvent):
                record=self.repo.getSync('chat','chat');record.title='renamed';record.approval_mode='plan'
                self.repo.updateSync(record,record.version)
        await self.runner().runStream('chat','chat','request',event,model=TestModel(call_tools=[], custom_output_text='done'))
        record=await self.repo.get('chat','chat')
        self.assertEqual((record.title,record.approval_mode),('renamed','plan'))
        self.assertEqual(len(historyToMessages(record.history)),2)

    async def test_archived_prefix_is_not_discarded(self):
        prefix=[ModelRequest(parts=[UserPromptPart(content='archived')]),ModelResponse(parts=[TextPart(content='old')])]
        self.chat.history=prefix+[ModelRequest(parts=[UserPromptPart(content='recent')]),ModelResponse(parts=[TextPart(content='new')])]
        self.chat.summary='summary';self.chat.compacted_up_to=2
        await self.repo.update(self.chat,0)
        await self.runner().runStream('chat','chat','next',model=TestModel(call_tools=[], custom_output_text='answer'))
        record=await self.repo.get('chat','chat')
        self.assertEqual(historyToJson(record.history[:2]),historyToJson(prefix))
        self.assertEqual(len(historyToMessages(record.history)),6)

    async def test_generated_image_metadata_survives_reload(self):
        toolset=FunctionToolset()
        @toolset.tool_plain(metadata={"modes":["chat","session"]})
        def image():
            return ToolReturn(return_value='image saved',metadata={'images':[{'attachment_id':'img','filename':'x.png','mime_type':'image/png'}]})
        events=[]
        await self.runner(extra_toolsets=[toolset]).runStream('chat','chat','draw',events.append,model=modelCalling('image',{}))
        self.assertTrue(any(isinstance(e,ImageEvent) for e in events))
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        self.assertEqual([m['attachment_id'] for m in rows if m['type']=='image'],['img'])

    async def test_workspace_approval_denial_does_not_write(self):
        workspace=WorkspaceManager();workspace.ensureBound('session',str(self.root))
        runner=self.runner(workspace_manager=workspace,permission_policy=PermissionPolicy(PermissionsConfig(mode='ask')))
        def event(ev):
            if isinstance(ev,ApprovalRequiredEvent):
                asyncio.create_task(self.broker.resolve(ev.approval_id,{'approved':False,'reason':'keep original'}))
        await runner.runStream('session','session','create',event,model=modelCalling('write_file',{'path':'denied.txt','content':'data'}))
        self.assertFalse((self.root/'denied.txt').exists())
        interactions=await self.repo.listInteractions('approval')
        self.assertEqual(interactions[0]['status'],'rejected')
        self.assertEqual(interactions[0]['resolution']['reason'],'keep original')

    async def test_workspace_approval_executes_once_and_persists(self):
        workspace=WorkspaceManager();workspace.ensureBound('session',str(self.root))
        runner=self.runner(workspace_manager=workspace,permission_policy=PermissionPolicy())
        def event(ev):
            if isinstance(ev,ApprovalRequiredEvent):
                asyncio.create_task(self.broker.resolve(ev.approval_id,{'approved':True}))
        await runner.runStream('session','session','create',event,model=modelCalling('write_file',{'path':'accepted.txt','content':'data'}))
        self.assertEqual((self.root/'accepted.txt').read_text(),'data')
        self.assertEqual((await self.repo.listInteractions('approval'))[0]['status'],'approved')
        self.assertEqual(await self.broker.pending(),[])

    async def test_unattended_run_does_not_wait_for_approval(self):
        workspace=WorkspaceManager();workspace.ensureBound('session',str(self.root))
        runner=self.runner(workspace_manager=workspace,permission_policy=PermissionPolicy())
        await asyncio.wait_for(runner.runStream('session','session','create',model=modelCalling('write_file',{'path':'unattended.txt','content':'data'}),allow_interactions=False),3)
        self.assertFalse((self.root/'unattended.txt').exists())
        self.assertEqual(await self.broker.pending(),[])

    async def test_question_is_owner_bound_and_resumes(self):
        runner=self.runner()
        def event(ev):
            if isinstance(ev,AskUserRequiredEvent):
                asyncio.create_task(self.broker.resolve(ev.ask_id,'blue'))
        await runner.runStream('chat','chat','ask',event,model=modelCalling('ask_user',{'question':'color?','options':['blue','red'],'allow_chat':False}))
        interactions=await self.repo.listInteractions('ask_user')
        self.assertEqual((interactions[0]['owner_type'],interactions[0]['owner_id']),('chat','chat'))
        self.assertEqual(interactions[0]['status'],'answered')

    async def test_text_question_with_null_or_missing_options_resumes_in_chat_and_session(self):
        for owner_type in ("chat", "session"):
            for variant in ("null", "missing"):
                with self.subTest(owner_type=owner_type, options=variant):
                    owner_id = f"ask-{owner_type}-{variant}"
                    await self.repo.create(ConversationRecord(
                        owner_type=owner_type, owner_id=owner_id, title="Synthetic question",
                        workspace_path=str(self.root) if owner_type == "session" else None))
                    seen = []
                    def event(ev):
                        if isinstance(ev, AskUserRequiredEvent):
                            seen.append(ev)
                            asyncio.create_task(self.broker.resolve(ev.ask_id, "synthetic answer"))
                    args = {"question": "Synthetic question?"}
                    if variant == "null":
                        args["options"] = None
                    await asyncio.wait_for(self.runner().runStream(
                        owner_type, owner_id, "ask", event,
                        model=modelCalling("ask_user", args)), 5)
                    self.assertEqual(len(seen), 1)
                    self.assertEqual(seen[0].options, [])
                    self.assertTrue(seen[0].allow_chat)
                    interactions = [item for item in await self.repo.listInteractions("ask_user")
                                    if item["owner_id"] == owner_id]
                    self.assertEqual(interactions[0]["status"], "answered")
                    self.assertEqual(interactions[0]["payload"]["options"], [])
                    saved = await self.repo.get(owner_type, owner_id)
                    returned = next(part for message in saved.history for part in message.parts
                                    if isinstance(part, ToolReturnPart) and part.tool_name == "ask_user")
                    self.assertIn("synthetic answer", str(returned.content))
                    self.assertEqual(await self.broker.pending(), [])

    async def test_abort_pending_approval_cleans_broker_and_run(self):
        workspace=WorkspaceManager();workspace.ensureBound('session',str(self.root))
        runner=self.runner(workspace_manager=workspace,permission_policy=PermissionPolicy())
        waiting=asyncio.Event()
        def event(ev):
            if isinstance(ev,ApprovalRequiredEvent):waiting.set()
        task=asyncio.create_task(runner.runStream('session','session','create',event,model=modelCalling('write_file',{'path':'abort.txt','content':'data'})))
        await asyncio.wait_for(waiting.wait(),3)
        self.assertTrue(await runner.abortAndWait('session','session'))
        await task
        self.assertFalse((self.root/'abort.txt').exists())
        self.assertEqual(await self.broker.pending(),[])
        self.assertFalse(runner.isBusy('session','session'))

    async def test_owner_busy_and_workspace_busy_do_not_start_second_run(self):
        started=asyncio.Event();release=asyncio.Event()
        async def stream(messages,info):
            started.set();await release.wait();yield 'done'
        runner=self.runner()
        task=asyncio.create_task(runner.runStream('session','session','one',model=FunctionModel(stream_function=stream)))
        await asyncio.wait_for(started.wait(),3)
        with self.assertRaises(OwnerBusyError):
            await runner.runStream('session','session','two',model=TestModel())
        other=self.session.model_copy(update={'owner_id':'other'})
        await self.repo.create(other)
        with self.assertRaises(WorkspaceBusyError):
            await runner.runStream('session','other','two',model=TestModel())
        release.set();await task

    async def test_different_owners_can_progress_concurrently(self):
        started=asyncio.Event();release=asyncio.Event()
        async def stream(messages,info):
            started.set();await release.wait();yield 'done'
        runner=self.runner()
        task=asyncio.create_task(runner.runStream('session','session','one',model=FunctionModel(stream_function=stream)))
        await asyncio.wait_for(started.wait(),3)
        self.assertEqual(await runner.runStream('chat','chat','two',model=TestModel(call_tools=[], custom_output_text='parallel')),'parallel')
        release.set();await task

    async def test_run_budget_snapshot_survives_settings_change_during_approval(self):
        config=SimpleNamespace(agentRunTimeoutSeconds=0,maxToolResultChars=8000,
            maxModelRequestsPerRun=3,maxToolCallsPerRun=64,maxTotalTokensPerRun=0)
        workspace=WorkspaceManager();workspace.ensureBound('session',str(self.root))
        runner=self.runner(workspace_manager=workspace,permission_policy=PermissionPolicy(),runtime_config=config)
        def event(ev):
            if isinstance(ev,ApprovalRequiredEvent):
                config.maxModelRequestsPerRun=1
                asyncio.create_task(self.broker.resolve(ev.approval_id,{'approved':True}))
        result=await runner.runStream('session','session','create',event,
            model=modelCalling('write_file',{'path':'snapshot.txt','content':'data'}))
        self.assertEqual(result,'done')
        self.assertEqual((self.root/'snapshot.txt').read_text(),'data')

    async def test_unified_result_reaches_model_events_and_saved_history(self):
        tools = FunctionToolset()
        @tools.tool_plain(metadata={"modes":["chat","session"]})
        def evidence() -> dict:
            return {"topic_id": 42, "content": "界" * 30000}
        seen = []
        async def stream(messages, info):
            results = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
            if not results:
                yield {0: DeltaToolCall(name="evidence", json_args="{}", tool_call_id="evidence-1")}
            else:
                seen.append(results[-1].content)
                yield "done"
        events=[]
        await self.runner(extra_toolsets=[tools]).runStream('chat','chat','read',events.append, model=FunctionModel(stream_function=stream))
        from agent.runtime.ToolResultPolicy import serialize
        self.assertTrue(seen[0]['truncated'])
        self.assertEqual(seen[0]['content']['topic_id'],42)
        self.assertLessEqual(len(serialize(seen[0]['content'])),20000)
        saved=await self.repo.get('chat','chat')
        returned=[p for m in saved.history for p in m.parts if isinstance(p,ToolReturnPart)][0]
        self.assertEqual(returned.content,seen[0])
        event=next(e for e in events if type(e).__name__=='ToolResultEvent')
        self.assertEqual(json.loads(event.result),seen[0])

    async def test_loop_compaction_preserves_canonical_tool_evidence(self):
        from agent.providers.ModelConfig import ModelConfig
        config=ModelConfig(type='openai',base_url='http://invalid',api_key='',model='fake',context_size=4000,compaction_threshold=2500,max_tokens=100)
        catalog=SimpleNamespace(resolve=lambda selection:SimpleNamespace(config=config),bind=lambda context:None,reset=lambda token:None)
        summaries=[]
        def summarize(old,messages):
            summaries.extend(messages)
            return 'Evidence summary; source topic 42; partial reading.'
        manager=CompactionManager(SimpleNamespace(summarize=summarize),TokenEstimator(),SimpleNamespace(compactionTargetRatio=.8,keepRecentTurns=2))
        tools=FunctionToolset()
        @tools.tool_plain(metadata={"modes":["chat","session"]})
        def evidence() -> str:
            return '界'*1800
        calls=0
        async def stream(messages,info):
            nonlocal calls
            if calls<5:
                calls+=1
                yield {0:DeltaToolCall(name='evidence',json_args='{}',tool_call_id=f'loop-{calls}')}
            else:
                yield 'done'
        result=await self.runner(extra_toolsets=[tools],model_catalog=catalog,compaction_manager=manager).runStream('chat','chat','read',model=FunctionModel(stream_function=stream))
        self.assertEqual(result,'done')
        saved=await self.repo.get('chat','chat')
        returns=[p for m in saved.history for p in m.parts if isinstance(p,ToolReturnPart)]
        self.assertEqual(len(returns),5)
        self.assertTrue(saved.compacted_up_to>0)
        self.assertTrue(any(isinstance(p,ToolReturnPart) for m in summaries for p in m.parts))

    async def test_request_limit_preserves_tool_progress_for_continue(self):
        tools=FunctionToolset()
        @tools.tool_plain(metadata={"modes":["chat","session"]})
        def evidence() -> str:
            return 'confirmed source 42/7'
        runtime=SimpleNamespace(agentRunTimeoutSeconds=0,maxModelRequestsPerRun=1,maxToolCallsPerRun=64,maxTotalTokensPerRun=0)
        result=await self.runner(extra_toolsets=[tools],runtime_config=runtime).runStream('chat','chat','read',model=modelCalling('evidence',{}))
        self.assertIn('达到本轮上限',result)
        saved=await self.repo.get('chat','chat')
        self.assertTrue(any(isinstance(p,ToolReturnPart) and '42/7' in str(p.content) for m in saved.history for p in m.parts))
        self.assertEqual(await self.runner().runStream('chat','chat','继续',model=TestModel(call_tools=[],custom_output_text='continued')),'continued')

    async def test_command_needs_no_shell_initialization_and_full_allows_external_workdir(self):
        from agent.shell.CommandExecutor import CommandExecutor
        manager=WorkspaceManager()
        self.session.approval_mode='full'
        await self.repo.update(self.session,0)
        with tempfile.TemporaryDirectory() as external:
            runner=self.runner(workspace_manager=manager,command_executor=CommandExecutor(),permission_policy=PermissionPolicy())
            result=await runner.runStream('session','session','run',model=modelCalling('run_command',{'command':'printf completed','workdir':external,'timeout':3}))
            self.assertEqual(result,'done')
            record=await self.repo.get('session','session')
            returned=next(p for m in record.history for p in m.parts if isinstance(p,ToolReturnPart) and p.tool_name == "run_command")
            self.assertEqual(returned.content['content']['workdir'],external)
            self.assertEqual(returned.content['content']['stdout'],'completed')
            self.assertNotIn('new_shell',buildAsyncWorkspaceToolset().tools)

    async def test_file_external_paths_depend_on_current_mode(self):
        with tempfile.TemporaryDirectory() as external:
            file=Path(external)/'source.txt';file.write_text('outside source')
            manager=WorkspaceManager()
            self.session.approval_mode='full';await self.repo.update(self.session,0)
            await self.runner(workspace_manager=manager).runStream('session','session','read',model=modelCalling('read_file',{'path':str(file)}))
            saved=await self.repo.get('session','session')
            returned=next(p for m in saved.history for p in m.parts if isinstance(p,ToolReturnPart) and p.tool_name == "read_file")
            self.assertIn('outside source',str(returned.content))
            self.session=ConversationRecord(owner_type='session',owner_id='limited',title='limited',workspace_path=str(self.root))
            await self.repo.create(self.session)
            await self.runner(workspace_manager=manager).runStream('session','limited','read',model=modelCalling('read_file',{'path':str(file)}))
            saved=await self.repo.get('session','limited')
            returned=next(p for m in saved.history for p in m.parts if isinstance(p,ToolReturnPart) and p.tool_name == "read_file")
            self.assertEqual(returned.outcome,'failed')
            self.assertIn('escapes workspace',str(returned.content))


class NativeHistoryAndMigrationTest(unittest.TestCase):
    def test_user_turns_include_tool_batches_and_skip_binary_relays(self):
        history=[ModelRequest(parts=[UserPromptPart(content='one')]),
            ModelResponse(parts=[ToolCallPart(tool_name='read',tool_call_id='c',args={})]),
            ModelRequest(parts=[ToolReturnPart(tool_name='read',tool_call_id='c',content='result')]),
            ModelResponse(parts=[TextPart(content='answer')]),
            ModelRequest(parts=[UserPromptPart(content='two')]),ModelResponse(parts=[TextPart(content='answer')])]
        spans=conversationTurnSpans(history)
        self.assertEqual([(s.start,s.end) for s in spans],[(0,4),(4,6)])

    def test_compaction_preserves_complete_turn_and_full_history(self):
        history=[part for index in range(4) for part in (ModelRequest(parts=[UserPromptPart(content=f'user {index}')]),ModelResponse(parts=[TextPart(content='answer')]))]
        owner=ConversationRecord(owner_type='chat',owner_id='x',title='x',history=history)
        config=SimpleNamespace(contextCompactionThreshold=100000,compactionTargetRatio=.8,keepRecentTurns=2)
        summarizer=SimpleNamespace(summarize=lambda old,messages:'summary')
        cm=CompactionManager(summarizer,TokenEstimator(),config)
        before=historyToJson(owner.history)
        result=cm.compactNow(owner)
        self.assertEqual(owner.compacted_up_to,4)
        self.assertEqual(historyToJson(owner.history),before)
        self.assertEqual(result['summary'],'summary')

    def test_compaction_failure_leaves_cursor_and_summary_unchanged(self):
        owner=ConversationRecord(owner_type='chat',owner_id='x',title='x',summary='old',history=[
            ModelRequest(parts=[UserPromptPart(content='one')]),ModelResponse(parts=[TextPart(content='a')]),
            ModelRequest(parts=[UserPromptPart(content='two')]),ModelResponse(parts=[TextPart(content='b')])])
        config=SimpleNamespace(contextCompactionThreshold=100000,compactionTargetRatio=.8,keepRecentTurns=1)
        cm=CompactionManager(SimpleNamespace(summarize=lambda *a:''),TokenEstimator(),config)
        self.assertTrue(cm.compactNow(owner)['failed'])
        self.assertEqual((owner.compacted_up_to,owner.summary),(0,'old'))

    def test_legacy_json_import_is_read_only_idempotent_and_tombstoned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo=ConversationRepository(root/'db');repo.initializeSync()
            path=root/'legacy.json';source={'chat_id':'old','title':'old','messages':[
                {'_type':'user','content':'question'}, {'_type':'tool_call','content':'','tool_name':'a','tool_call_id':'a','arguments':{}},
                {'_type':'tool_call','content':'','tool_name':'b','tool_call_id':'b','arguments':{}},
                {'_type':'tool_result','tool_name':'a','tool_call_id':'a','result':'a'},
                {'_type':'tool_result','tool_name':'b','tool_call_id':'b','result':'b'},
                {'_type':'assistant','content':'answer'}], 'compacted_up_to':3}
            path.write_text(json.dumps(source));before=path.read_bytes()
            record=repo._migrateLegacyFileSync(path,'chat')
            self.assertEqual(record.compacted_up_to,0)
            self.assertEqual(len(record.history),4)
            self.assertEqual(path.read_bytes(),before)
            repo.createSync(record);repo.deleteSync('chat','old')
            self.assertTrue(repo.isTombstonedSync('chat','old'))

    def test_sqlite_v1_cursor_and_error_marker_upgrade_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'db';repo=ConversationRepository(path);repo.initializeSync()
            record=ConversationRecord(owner_type='chat',owner_id='old',title='old',history=[
                ModelRequest(parts=[UserPromptPart(content='question')]),
                ModelResponse(parts=[ToolCallPart(tool_name='a',args={},tool_call_id='a'),ToolCallPart(tool_name='b',args={},tool_call_id='b')]),
                ModelRequest(parts=[ToolReturnPart(tool_name='a',content='a',tool_call_id='a'),ToolReturnPart(tool_name='b',content='b',tool_call_id='b')]),
                ModelResponse(parts=[TextPart(content='⟦error⟧ failed')])])
            repo.createSync(record)
            with sqlite3.connect(path) as db:
                db.execute("UPDATE schema_meta SET value='1' WHERE key='version'")
                db.execute('UPDATE conversations SET compacted_up_to=3')
            repo.initializeSync();upgraded=repo.getSync('chat','old')
            self.assertEqual(upgraded.compacted_up_to,0)
            self.assertEqual(historyToMessages(upgraded.history)[-1]['type'],'error')
            repo.initializeSync();self.assertEqual(repo.getSync('chat','old').compacted_up_to,0)

    def test_service_reads_fresh_metadata_without_global_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo=ConversationRepository(Path(tmp)/'db');repo.initializeSync()
            service=ConversationService(repo,'chat');record=service.new('one')
            fresh=repo.getSync('chat',record.owner_id);fresh.title='two';repo.updateSync(fresh,fresh.version)
            self.assertEqual(service.loadOrGet(record.owner_id).title,'two')
            self.assertFalse(hasattr(service,'current'))
            self.assertFalse(hasattr(service,'saveAll'))

    def test_rule_save_failure_does_not_grant_permission(self):
        with tempfile.TemporaryDirectory() as tmp:
            rules=PermissionRules(PermissionsConfig(),Path(tmp)/'permissions.json')
            policy=PermissionPolicy(rules.config,rules.session_allow,rules.session_deny)
            with patch('agent.approval.PermissionRules.savePermissionsConfig',side_effect=OSError('disk failed')):
                with self.assertRaises(OSError):rules.addRule('allow','run_command','echo x')
            self.assertEqual(policy.decide('run_command',{'command':'echo x'},'shell').action,'approval')
            rules.addRule('allow','run_command','echo x')
            self.assertEqual(policy.decide('run_command',{'command':'echo x'},'shell').action,'allow')
