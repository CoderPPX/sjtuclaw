"""Synthetic SSE frames through the real native provider, with no external HTTP."""
from __future__ import annotations

import json
import unittest
import httpx2
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.toolsets import FunctionToolset
from agent.conversations.HistoryCodec import historyToMessages
from tests import test_native_runtime as fixtures


def frame(delta:dict,finish:str|None=None)->bytes:
    value={'id':'synthetic-response','object':'chat.completion.chunk','created':1,'model':'synthetic-model',
           'choices':[{'index':0,'delta':delta,'finish_reason':finish}]}
    return ('data: '+json.dumps(value)+'\n\n').encode()


class SplitStream(httpx2.AsyncByteStream):
    def __init__(self,data:bytes)->None:self.data=data
    async def __aiter__(self):
        for start in range(0,len(self.data),17):yield self.data[start:start+17]


class NativeResponseProtocolTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.NativeRunnerTest.asyncSetUp
    asyncTearDown=fixtures.NativeRunnerTest.asyncTearDown
    runner=fixtures.NativeRunnerTest.runner

    async def invoke(self,responses:list[bytes],**kwargs):
        calls=[]
        def handle(request):
            self.assertEqual(request.url.host,'synthetic.invalid')
            calls.append(request)
            return httpx2.Response(200,headers={'Content-Type':'text/event-stream'},
                                   stream=SplitStream(responses[min(len(calls)-1,len(responses)-1)]+b'data: [DONE]\n\n'))
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handle),trust_env=False) as client:
            model=OpenAIChatModel('synthetic-model',provider=OpenAIProvider(base_url='https://synthetic.invalid/v1',api_key='synthetic',http_client=client))
            result=None
            try:result=await self.runner(**kwargs).runStream('chat','chat','synthetic input',model=model)
            except Exception as error:result=error
        return result,calls

    async def test_split_thinking_text_and_tool_arguments_survive_native_parser(self)->None:
        tools=FunctionToolset();executed=[]
        @tools.tool_plain(metadata={'modes':['chat','session']})
        def probe(value:int)->str:
            executed.append(value);return 'evidence'
        first=(frame({'reasoning_content':'synthetic thinking'})+frame({'content':'checking'})+
            frame({'tool_calls':[{'index':0,'id':'probe-call','type':'function','function':{'name':'probe','arguments':'{"value":'}}]})+
            frame({'tool_calls':[{'index':0,'function':{'arguments':'7}'}}]})+frame({},'tool_calls'))
        result,calls=await self.invoke([first,frame({'content':'final answer'})+frame({},'stop')],extra_toolsets=[tools])
        self.assertEqual(result,'final answer');self.assertEqual(executed,[7]);self.assertEqual(len(calls),2)
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        self.assertEqual([r['content'] for r in rows if r['type']=='assistant'],['checking','final answer'])
        self.assertEqual(next(r['tool_call_id'] for r in rows if r['type']=='tool_result'),'probe-call')

    async def test_thinking_only_can_recover_without_fake_tool_result(self)->None:
        bad=frame({'reasoning_content':'synthetic thinking'})+frame({},'stop')
        result,calls=await self.invoke([bad,bad,frame({'content':'recovered'})+frame({},'stop')])
        self.assertEqual(result,'recovered');self.assertEqual(len(calls),3)
        self.assertFalse(any(r['type']=='tool_result' for r in historyToMessages((await self.repo.get('chat','chat')).history)))

    async def test_length_does_not_consume_retries_or_hide_reason(self)->None:
        result,calls=await self.invoke([frame({'reasoning_content':'synthetic thinking'})+frame({},'length')])
        self.assertIsInstance(result,Exception);self.assertEqual(len(calls),1)
        self.assertEqual(result.ui_descriptor['code'],'errors.outputLength')

    async def test_content_filter_is_distinct_from_empty_output(self)->None:
        result,calls=await self.invoke([frame({},'content_filter')])
        self.assertIsInstance(result,Exception);self.assertEqual(len(calls),1)
        self.assertEqual(result.ui_descriptor['code'],'errors.modelFiltered')

    async def test_anthropic_thinking_and_text_frames_preserve_native_output(self)->None:
        import httpx
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider
        def event(kind,payload):
            return f'event: {kind}\ndata: {json.dumps({"type":kind,**payload})}\n\n'.encode()
        wire=b''.join([
            event('message_start',{'message':{'id':'synthetic','type':'message','role':'assistant','model':'claude-synthetic','content':[],'stop_reason':None,'stop_sequence':None,'usage':{'input_tokens':1,'output_tokens':0}}}),
            event('content_block_start',{'index':0,'content_block':{'type':'thinking','thinking':''}}),
            event('content_block_delta',{'index':0,'delta':{'type':'thinking_delta','thinking':'synthetic reasoning'}}),
            event('content_block_stop',{'index':0}),
            event('content_block_start',{'index':1,'content_block':{'type':'text','text':''}}),
            event('content_block_delta',{'index':1,'delta':{'type':'text_delta','text':'visible answer'}}),
            event('content_block_stop',{'index':1}),
            event('message_delta',{'delta':{'stop_reason':'end_turn','stop_sequence':None},'usage':{'output_tokens':3}}),
            event('message_stop',{}),
        ])
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                for start in range(0,len(wire),19):yield wire[start:start+19]
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Stream())),trust_env=False) as client:
            model=AnthropicModel('claude-synthetic',provider=AnthropicProvider(base_url='https://synthetic.invalid',api_key='synthetic',http_client=client))
            self.assertEqual(await self.runner().runStream('chat','chat','synthetic input',model=model),'visible answer')
        rows=historyToMessages((await self.repo.get('chat','chat')).history)
        self.assertEqual(rows[-1]['content'],'visible answer')
        self.assertFalse(any(r['type']=='tool_result' for r in rows))
