"""Context/summary behavior using canonical provider-native messages."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from pydantic_ai.messages import ModelRequest, ModelResponse, UserPromptPart, TextPart, ToolReturnPart, SystemPromptPart
from agent.context.ContextBuilder import ContextBuilder
from agent.context.Summarizer import Summarizer
from agent.context.TokenEstimator import TokenEstimator
from agent.conversations.Conversation import ConversationRecord
from agent.conversations.HistoryCodec import historyToJson
from agent.providers.AuxiliaryTypes import AuxiliaryStreamDelta

class NativeContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.soul=self.root/'soul.md';self.soul.write_text('persona')
        with patch('agent.context.ContextBuilder.SOUL_PATH',self.soul),patch('agent.context.ContextBuilder.MemoryStore',return_value=SimpleNamespace(list=lambda:[])):
            self.builder=ContextBuilder(SimpleNamespace(maxToolResultContextTokens=128))
        self.owner=ConversationRecord(owner_type='chat',owner_id='owner',title='Chat')
    def tearDown(self):
        self.tmp.cleanup()
    def test_build_includes_summary_and_uncompacted_native_window(self):
        self.owner.history=[ModelRequest(parts=[UserPromptPart(content='old')]),ModelResponse(parts=[TextPart(content='answer')]),ModelRequest(parts=[UserPromptPart(content='recent')])]
        self.owner.summary='summary';self.owner.compacted_up_to=2
        view=self.builder.build(self.owner)
        self.assertIs(view[-1],self.owner.history[-1])
        self.assertTrue(any(isinstance(p,SystemPromptPart) and p.content=='[Summary] summary' for m in view for p in m.parts))
        self.assertFalse(any(isinstance(p,UserPromptPart) and p.content=='old' for m in view for p in m.parts))
    def test_attachment_presentation_is_once_and_native(self):
        attachment=SimpleNamespace(attachment_id='a',filename='a.txt',size=4,mime_type='text/plain',source='web_upload',original_path=None)
        service=SimpleNamespace(list=lambda owner:[attachment],loadContent=lambda owner,aid:b'text')
        self.builder.setAttachmentService(service)
        self.builder.presentNewAttachments(self.owner);self.builder.presentNewAttachments(self.owner)
        self.assertEqual(len(self.owner.history),1)
        self.assertEqual(self.owner.presented_attachment_ids,['a'])
        self.assertIn('text',self.owner.history[0].parts[0].content)
    def test_tool_result_budget_never_modifies_canonical_metadata_or_content(self):
        self.owner.history=[ModelRequest(parts=[ToolReturnPart(tool_name='read',tool_call_id='c',content='x'*5000,metadata={'extra':'keep'})])]
        before=historyToJson(self.owner.history)
        bounded=self.builder.build(self.owner)
        self.assertEqual(len(bounded[-1].parts[0].content),5000)
        self.assertEqual(bounded[-1].parts[0].metadata,{'extra':'keep'})
        self.assertEqual(historyToJson(self.owner.history),before)
    def test_explicit_selected_skill_only_in_session_scaffold(self):
        self.owner.selected_skill='demo'
        self.builder.setSkillRegistry(SimpleNamespace(index=lambda:[],get=lambda name:SimpleNamespace(toContextBlock=lambda:'skill instructions')))
        session=self.builder.build(self.owner,True);chat=self.builder.build(self.owner,False)
        self.assertIn('skill instructions',str(session));self.assertNotIn('skill instructions',str(chat))
    def test_summarizer_consumes_native_text_not_tool_observations(self):
        captured=[]
        def stream(messages):
            captured.extend(messages)
            yield AuxiliaryStreamDelta(type='text',text='summary')
            yield AuxiliaryStreamDelta(type='done')
        history=[ModelRequest(parts=[UserPromptPart(content='question')]),ModelRequest(parts=[ToolReturnPart(tool_name='read',content='secret tool body',tool_call_id='c')]),ModelResponse(parts=[TextPart(content='answer')])]
        self.assertEqual(Summarizer(SimpleNamespace(chatStream=stream)).summarize('',history),'summary')
        prompt=captured[0].parts[-1].content
        self.assertIn('question',prompt);self.assertIn('answer',prompt);self.assertIn('secret tool body',prompt)

class NativeConfigPublicationTest(unittest.TestCase):
    def test_runtime_settings_save_preserves_unexposed_native_budgets(self):
        import json
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from gateway.ConfigRouter import ConfigRouter, RuntimeConfigPayload
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'runtime.json'
            value=RuntimeConfigPayload().model_dump() | {'max_model_requests_per_run':9,'max_total_tokens_per_run':3000,'max_concurrent_runs':2}
            path.write_text(json.dumps(value))
            app=FastAPI();app.include_router(ConfigRouter().createRouter())
            with patch('gateway.ConfigRouter.RUNTIME_PATH',path),TestClient(app) as client:
                response=client.put('/config/runtime',json={"max_tool_calls_per_run":7})
            self.assertEqual(response.status_code,200,response.text)
            saved=json.loads(path.read_text())
            self.assertEqual((saved['max_model_requests_per_run'],saved['max_total_tokens_per_run'],saved['max_concurrent_runs']),(9,3000,2))
            self.assertEqual(saved['max_tool_calls_per_run'],7)
    def test_invalid_runtime_settings_do_not_overwrite_file(self):
        import json
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from gateway.ConfigRouter import ConfigRouter, RuntimeConfigPayload
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'runtime.json';path.write_text(json.dumps(RuntimeConfigPayload().model_dump()))
            before=path.read_bytes();payload=RuntimeConfigPayload().model_dump();payload['command_timeout_seconds']=3601
            app=FastAPI();app.include_router(ConfigRouter().createRouter())
            with patch('gateway.ConfigRouter.RUNTIME_PATH',path),TestClient(app) as client:
                response=client.put('/config/runtime',json=payload)
            self.assertEqual(response.status_code,422)
            self.assertEqual(path.read_bytes(),before)

class AuxiliaryNativeStreamTest(unittest.TestCase):
    def test_auxiliary_stream_uses_deltas_and_reports_truncation(self):
        from agent.providers.PydanticCatalogClient import PydanticCatalogClient
        from unittest.mock import MagicMock
        from types import SimpleNamespace
        from contextlib import asynccontextmanager
        async def chunks(**kwargs):
            self.assertEqual(kwargs, {"delta":True})
            yield 'first'
            yield ' second'
        result=SimpleNamespace(stream_text=chunks,response=SimpleNamespace(finish_reason='length'))
        @asynccontextmanager
        async def manager(**kwargs):
            yield result
        agent=SimpleNamespace(run_stream=manager)
        client=PydanticCatalogClient(object())
        with patch.object(client,'_model',return_value=(object(),{})),patch('agent.providers.PydanticCatalogClient.Agent',return_value=agent):
            frames=list(client.chatStream([ModelRequest(parts=[UserPromptPart(content='summarize')])]))
        self.assertEqual(''.join(frame.text for frame in frames if frame.type=='text'),'first second')
        self.assertEqual(frames[-1].stop_reason,'max_tokens')
