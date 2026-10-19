"""PC browser API contract on the sole repository/runner production chain."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel
from pydantic_ai.messages import ModelRequest, SystemPromptPart
from agent.approval.InteractionBroker import InteractionBroker
from agent.approval.PermissionRules import PermissionRules
from agent.approval.PermissionsConfig import PermissionsConfig
from agent.conversations.Conversation import ConversationRecord
from agent.conversations.ConversationRepository import ConversationRepository
from agent.conversations.ConversationService import ConversationService
from agent.runtime.ConversationRunner import PydanticConversationRunner
from agent.workspace.WorkspaceManager import WorkspaceManager
from gateway.GatewayServer import createGatewayApp

class NativeGatewayTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.repo=ConversationRepository(self.root/'db');self.repo.initializeSync()
        self.sessions=ConversationService(self.repo,'session');self.chats=ConversationService(self.repo,'chat')
        self.broker=InteractionBroker();self.rules=PermissionRules(PermissionsConfig(),self.root/'permissions.json')
        self.ctx=SimpleNamespace(build=lambda owner,include_skills=True:[ModelRequest(parts=[SystemPromptPart(content='instructions')]),*owner.history],
                                 presentNewAttachments=lambda owner:None,boundToolResults=lambda history:history)
        self.runner=PydanticConversationRunner(repository=self.repo,context_builder=self.ctx,
            model_resolver=lambda owner:TestModel(call_tools=[],custom_output_text='reply'),interaction_broker=self.broker)
        self.app=createGatewayApp(self.sessions,chat_manager=self.chats,workspace_manager=WorkspaceManager(),
            pydantic_runner=self.runner,conversation_repository=self.repo,interaction_broker=self.broker,permission_rules=self.rules)
        self.client=TestClient(self.app,base_url='http://localhost');self.client.__enter__()
    def tearDown(self):
        self.client.__exit__(None,None,None);self.tmp.cleanup()
    def chat(self,title='chat'):
        response=self.client.post('/chats',json={'title':title});self.assertEqual(response.status_code,200)
        return response.json()['chat_id']
    def test_chat_crud_and_native_history_after_http_run(self):
        owner=self.chat()
        response=self.client.post('/chat',json={'chat_id':owner,'message':'hello'})
        self.assertEqual(response.json()['assistant_message'],'reply')
        result=self.client.get('/chats/'+owner).json()
        self.assertEqual([m['type'] for m in result['messages']],['user','assistant'])
        self.client.patch('/chats/'+owner,json={'title':'renamed'})
        self.assertEqual(self.repo.getSync('chat',owner).title,'renamed')
        self.assertEqual(self.client.delete('/chats/'+owner).status_code,200)
        self.assertEqual(self.client.get('/chats/'+owner).status_code,404)
        self.assertTrue(self.repo.isTombstonedSync('chat',owner))
    def test_session_requires_real_directory_and_cannot_change_it(self):
        self.assertEqual(self.client.post('/sessions',json={'workspace':str(self.root/'missing')}).status_code,400)
        response=self.client.post('/sessions',json={'workspace':str(self.root),'title':'session'})
        self.assertEqual(response.status_code,200)
        owner=response.json()['session_id']
        self.assertEqual(self.repo.getSync('session',owner).workspace_path,str(self.root.resolve()))
        self.assertEqual(self.client.patch('/sessions/'+owner,json={'workspace':'/'}).status_code,422)
    def test_busy_owner_rejects_delete_and_keeps_history(self):
        owner=self.chat()
        with patch.object(self.runner,'isBusy',return_value=True):
            self.assertEqual(self.client.delete('/chats/'+owner).status_code,409)
        self.assertIsNotNone(self.repo.getSync('chat',owner))
    def test_sse_stream_matches_reloaded_history(self):
        owner=self.chat()
        response=self.client.post('/chat/stream',json={'chat_id':owner,'message':'hello'})
        frames=[json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        self.assertEqual(next(frame['full_text'] for frame in frames if frame['type']=='done'),'reply')
        self.assertEqual(self.client.get('/chats/'+owner).json()['messages'][-1]['content'],'reply')
    def test_owner_type_is_not_inferred_from_current_view(self):
        owner=self.chat()
        self.assertEqual(self.client.post('/chat',json={'chat_id':owner,'session_id':'other','message':'x'}).status_code,422)
        self.assertIsNone(self.repo.getSync('session',owner))
    def interaction(self,kind,payload):
        owner=self.chat()
        async def create():
            await self.repo.startRun('run-'+owner,'chat',owner,'conversation',{})
            item=await self.broker.create('run-'+owner,kind,'call',payload,owner_type='chat',owner_id=owner)
            await self.repo.createInteraction(item.interaction_id,item.run_id,kind,'call',payload)
            return item
        return self.client.portal.call(create)
    def test_question_endpoint_reads_broker_question_and_validates_option(self):
        item=self.interaction('ask_user',{'question':'color','options':['blue'],'allow_chat':False})
        response=self.client.get('/asks/'+item.interaction_id)
        self.assertEqual(response.json()['owner_id'],item.owner_id)
        self.assertEqual(self.client.post('/asks/'+item.interaction_id+'/answer',json={'answer':'red'}).status_code,400)
        self.assertEqual(self.client.post('/asks/'+item.interaction_id+'/answer',json={'answer':'blue'}).status_code,200)
        self.assertEqual(self.client.post('/asks/'+item.interaction_id+'/answer',json={'answer':'blue'}).status_code,404)
    def test_approval_route_cannot_answer_a_question(self):
        item=self.interaction('ask_user',{'question':'color','options':[],'allow_chat':True})
        self.assertEqual(self.client.post('/approvals/'+item.interaction_id+'/approve').status_code,404)
        self.assertFalse(item.future.done())
    def test_approval_decision_is_once_and_owner_id_is_correct(self):
        item=self.interaction('approval',{'tool_name':'write_file','arguments':{'path':'x'}})
        response=self.client.get('/approvals/'+item.interaction_id).json()
        self.assertEqual(response['chat_id'],item.owner_id)
        self.assertEqual(response['run_id'],item.run_id)
        self.assertNotEqual(response['chat_id'],response['run_id'])
        self.assertEqual(self.client.post('/approvals/'+item.interaction_id+'/reject',json={'reason':'keep file'}).status_code,200)
        self.assertEqual(self.client.post('/approvals/'+item.interaction_id+'/approve').status_code,404)
    def test_permission_rule_api_persists_and_updates_live_config(self):
        response=self.client.post('/approvals/rules',json={'kind':'allow','tool':'run_command','pattern':'echo x'})
        self.assertEqual(response.status_code,200)
        self.assertTrue((self.root/'permissions.json').exists())
        self.assertEqual(self.client.get('/permissions').json()['allow'][0]['pattern'],'echo x')

    def test_failed_stream_emits_one_error_and_keeps_a_valid_sse_end(self):
        from pydantic_ai.models.function import FunctionModel,DeltaThinkingPart
        async def stream(messages,info):
            yield {0:DeltaThinkingPart(content='synthetic thinking only')}
        self.runner._model_resolver=lambda owner:FunctionModel(stream_function=stream)
        owner=self.chat('synthetic failure')
        response=self.client.post('/chat/stream',json={'chat_id':owner,'message':'synthetic'})
        self.assertEqual(response.status_code,200)
        frames=[json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        errors=[frame for frame in frames if frame['type']=='error']
        self.assertEqual(len(errors),1);self.assertEqual(errors[0]['code'],'errors.modelNoOutput')
        self.assertTrue(errors[0]['persisted'])
        self.assertEqual(next(frame for frame in reversed(frames) if frame['type']=='run_activity')['status'],'failed')

    def test_unknown_provider_error_matches_live_http_and_reloaded_history(self):
        from pydantic_ai.models.function import FunctionModel
        from pydantic_ai.exceptions import ModelHTTPError
        async def stream(messages, info):
            raise ModelHTTPError(502, 'synthetic-model', body={'error':{'message':
                'Synthetic upstream failure api_key=synthetic-secret'}})
            yield ''
        self.runner._model_resolver=lambda owner:FunctionModel(stream_function=stream)
        owner=self.chat('unknown synthetic failure')
        response=self.client.post('/chat/stream',json={'chat_id':owner,'message':'synthetic'})
        frames=[json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        error=next(frame for frame in frames if frame['type']=='error')
        self.assertEqual(error['code'],'errors.agentFailed')
        self.assertEqual(error['message'],'HTTP 502 · Synthetic upstream failure api_key=[redacted]')
        self.assertNotIn('synthetic-secret',response.text)
        stored=self.client.get('/chats/'+owner).json()['messages'][-1]
        self.assertEqual(stored['type'],'error')
        for key in ('message','detail','code'):
            self.assertEqual(stored['ui_message'][key],error[key])
        self.assertEqual(stored['content'],error['message'])
        response=self.client.post('/chat',json={'chat_id':owner,'message':'synthetic'})
        self.assertEqual(response.json()['error'],error['message'])
        self.assertEqual(response.json()['error_ui']['code'],error['code'])
