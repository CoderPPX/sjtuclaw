import asyncio
import json
import unittest
from unittest.mock import Mock
from pydantic_ai import RunContext, ToolFailed
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient, ShuiyuanApiError
from agent.tools.AsyncShuiyuanToolset import buildAsyncShuiyuanToolset
from agent.runtime.RunDeps import PydanticRunDeps


class ShuiyuanSemanticsTest(unittest.IsolatedAsyncioTestCase):
    def context(self, client):
        return RunContext(deps=PydanticRunDeps(owner_id='test',owner_type='chat',owner=None,shuiyuan_client=client),model=None,usage=None)

    async def test_batch_exact_order_missing_and_content(self):
        client=Mock(spec=ShuiyuanClient);client.getCurrentUsername.return_value='bot'
        def topic(tid,post_number):
            if post_number==2:raise ShuiyuanApiError('missing',404)
            return {'title':'topic','post_stream':{'posts':[{'post_number':post_number,'username':'same','name':'same','raw':'**source**'},{'post_number':99,'cooked':'surrounding'}]}}
        client.readTopic.side_effect=topic
        tool=buildAsyncShuiyuanToolset().tools['read_shuiyuan_posts'].function
        result=json.loads(await tool(self.context(client),42,[7,2,7,4]))
        self.assertEqual([p['post_number'] for p in result['posts']],[7,4])
        self.assertEqual(result['missing_post_numbers'],[2])
        self.assertEqual(result['posts'][0]['content'],'**source**')
        self.assertEqual(result['posts'][0]['username'],result['posts'][0]['name'])
        self.assertNotIn('post_id',str(result));self.assertNotIn('raw',result['posts'][0])

    async def test_batch_overflow_is_error_before_network(self):
        client=Mock(spec=ShuiyuanClient)
        tool=buildAsyncShuiyuanToolset().tools['read_shuiyuan_posts'].function
        with self.assertRaises(ToolFailed):await tool(self.context(client),42,list(range(1,22)))
        client.readTopic.assert_not_called()

    async def test_html_fallback_is_explicit_and_focus_has_no_surrounding(self):
        client=Mock(spec=ShuiyuanClient);client.getCurrentUsername.return_value='bot'
        client.readTopic.return_value={'post_stream':{'posts':[{'post_number':7,'cooked':'<p>body</p>'},{'post_number':9,'raw':'extra'}]}}
        tool=buildAsyncShuiyuanToolset().tools['read_shuiyuan_topic'].function
        result=json.loads(await tool(self.context(client),42,post_number=7))
        self.assertEqual(len(result['posts']),1)
        self.assertEqual(result['posts'][0]['content_format'],'html')
        self.assertEqual(result['posts'][0]['content'],'<p>body</p>')

    async def test_exact_reaction_timeout_queries_without_retoggle(self):
        from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig
        client=ShuiyuanClient(ShuiyuanConfig(api_key='fixture'))
        client.getPost=Mock(side_effect=[{'my_retorts':[]},{'my_retorts':[{'emoji':'heart'}]},{'my_retorts':[{'emoji':'heart'}]}])
        client._put=Mock(side_effect=ShuiyuanApiError('timeout'))
        self.assertEqual(client.reactToPost(7,'heart')['status'],'succeeded')
        client._put.assert_called_once()
        self.assertEqual(client.reactToPost(7,'heart')['status'],'succeeded')
        client._put.assert_called_once()
