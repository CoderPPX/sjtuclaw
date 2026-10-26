import json
import unittest
from unittest.mock import Mock
from pydantic_ai import RunContext, ToolFailed
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient, ShuiyuanApiError
from agent.tools.AsyncShuiyuanToolset import buildAsyncShuiyuanToolset
from agent.runtime.RunDeps import PydanticRunDeps


class ShuiyuanReadTest(unittest.IsolatedAsyncioTestCase):
    def context(self, client):
        return RunContext(deps=PydanticRunDeps(owner_id='test',owner_type='chat',owner=None,shuiyuan_client=client),model=None,usage=None)

    @staticmethod
    def client():
        client=Mock(spec=ShuiyuanClient);client.getCurrentUsername.return_value='bot'
        return client

    @staticmethod
    def tool():
        return buildAsyncShuiyuanToolset().tools['read_shuiyuan'].function

    async def test_exact_order_dedupe_missing_and_content(self):
        client=self.client()
        def topic(tid,post_number):
            if post_number==2:raise ShuiyuanApiError('missing',404)
            return {'title':'topic','post_stream':{'posts':[
                {'post_number':post_number,'username':'same','name':'same','raw':'**source**'},
                {'post_number':99,'cooked':'surrounding'}]}}
        client.readTopic.side_effect=topic
        result=json.loads(await self.tool()(self.context(client),42,[7,2,7,4]))
        self.assertEqual([p['post_number'] for p in result['posts']],[7,4])
        self.assertEqual(result['missing_post_numbers'],[2])
        self.assertEqual(result['posts'][0]['content'],'**source**')
        self.assertEqual(result['posts'][0]['username'],result['posts'][0]['name'])
        self.assertNotIn('id',result['posts'][0]);self.assertNotIn('raw',result['posts'][0])
        self.assertEqual([c.kwargs['post_number'] for c in client.readTopic.call_args_list],[7,2,4])

    async def test_page_reuse_harvests_other_requested_floors(self):
        client=self.client()
        client.readTopic.return_value={'title':'topic','post_stream':{'posts':[
            {'post_number':7,'raw':'seven'},{'post_number':9,'raw':'nine'},{'post_number':99,'raw':'extra'}]}}
        result=json.loads(await self.tool()(self.context(client),42,[7,9]))
        self.assertEqual([p['post_number'] for p in result['posts']],[7,9])
        client.readTopic.assert_called_once_with(42,post_number=7)

    async def test_nonconsecutive_floors_reuse_a_later_page(self):
        client=self.client()
        pages={7:[7],30:[30,43],43:[43]}
        def topic(tid,post_number):
            return {'title':'topic','post_stream':{'posts':[{'post_number':n,'raw':'body'} for n in pages[post_number]]}}
        client.readTopic.side_effect=topic
        result=json.loads(await self.tool()(self.context(client),42,[7,30,43]))
        self.assertEqual([p['post_number'] for p in result['posts']],[7,30,43])
        self.assertEqual([c.kwargs['post_number'] for c in client.readTopic.call_args_list],[7,30])
        self.assertEqual(result['missing_post_numbers'],[])

    async def test_overflow_is_error_before_network(self):
        client=self.client()
        with self.assertRaises(ToolFailed):await self.tool()(self.context(client),42,list(range(1,22)))
        client.readTopic.assert_not_called()

    async def test_html_fallback_is_explicit_and_no_surrounding(self):
        client=self.client()
        client.readTopic.return_value={'title':'topic','post_stream':{'posts':[
            {'post_number':7,'cooked':'<p>body</p>'},{'post_number':9,'raw':'extra'}]}}
        result=json.loads(await self.tool()(self.context(client),42,[7]))
        self.assertEqual(len(result['posts']),1)
        self.assertEqual(result['posts'][0]['content_format'],'html')
        self.assertEqual(result['posts'][0]['content'],'<p>body</p>')

    async def test_reply_edges_are_int_lists(self):
        client=self.client()
        client.readTopic.return_value={'title':'topic','post_stream':{'posts':[
            {'post_number':36,'id':33,'reply_to_post_number':30,'reply_count':1,'raw':'b'}]}}
        client.getPostReplies.return_value=[{'post_number':43},{'post_number':47},{'post_number':43}]
        result=json.loads(await self.tool()(self.context(client),42,[36]))
        post=result['posts'][0]
        self.assertEqual(post['reply_to'],30)
        self.assertEqual(post['replies'],[43,47])
        self.assertTrue(all(type(n) is int for n in post['replies']))
        client.getPostReplies.assert_called_once_with(33)

    async def test_root_and_no_replies_skip_fetch(self):
        client=self.client()
        client.readTopic.return_value={'title':'topic','post_stream':{'posts':[
            {'post_number':1,'id':10,'raw':'root'}]}}
        result=json.loads(await self.tool()(self.context(client),42,[1]))
        self.assertIsNone(result['posts'][0]['reply_to'])
        self.assertEqual(result['posts'][0]['replies'],[])
        client.getPostReplies.assert_not_called()

    async def test_reply_failure_is_null_not_empty(self):
        client=self.client()
        client.readTopic.return_value={'title':'topic','post_stream':{'posts':[
            {'post_number':36,'id':33,'reply_count':2,'raw':'b'}]}}
        client.getPostReplies.side_effect=ShuiyuanApiError('boom',500)
        result=json.loads(await self.tool()(self.context(client),42,[36]))
        self.assertIsNone(result['posts'][0]['replies'])
        self.assertEqual(result['posts'][0]['content'],'b')

    async def test_replies_fetch_only_for_posts_with_replies(self):
        client=self.client()
        pages={1:[{'post_number':1,'id':10,'raw':'root'}],
               36:[{'post_number':36,'id':33,'reply_count':1,'raw':'b'}]}
        client.readTopic.side_effect=lambda tid,post_number:{'title':'topic','post_stream':{'posts':pages[post_number]}}
        client.getPostReplies.return_value=[{'post_number':43}]
        result=json.loads(await self.tool()(self.context(client),42,[1,36]))
        self.assertEqual([p['post_number'] for p in result['posts']],[1,36])
        client.getPostReplies.assert_called_once_with(33)

    async def test_exact_reaction_timeout_queries_without_retoggle(self):
        from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig
        client=ShuiyuanClient(ShuiyuanConfig(api_key='fixture'))
        client.getPost=Mock(side_effect=[{'my_retorts':[]},{'my_retorts':[{'emoji':'heart'}]},{'my_retorts':[{'emoji':'heart'}]}])
        client._put=Mock(side_effect=ShuiyuanApiError('timeout'))
        self.assertEqual(client.reactToPost(7,'heart')['status'],'succeeded')
        client._put.assert_called_once()
        self.assertEqual(client.reactToPost(7,'heart')['status'],'succeeded')
        client._put.assert_called_once()


class ShuiyuanPollTest(unittest.IsolatedAsyncioTestCase):
    """read_shuiyuan_poll: visibility semantics, voter list, failure handling."""

    VISIBLE_POLL = {
        'name': 'poll', 'title': '方案选择', 'type': 'regular', 'status': 'open',
        'results': 'always', 'public': True, 'voters': 100,
        'options': [{'id': 'opt-a', 'html': '方案 A', 'votes': 60},
                    {'id': 'opt-b', 'html': '方案 B', 'votes': 40}],
    }

    def context(self, client):
        return RunContext(deps=PydanticRunDeps(owner_id='test',owner_type='chat',owner=None,shuiyuan_client=client),model=None,usage=None)

    @staticmethod
    def client():
        client=Mock(spec=ShuiyuanClient);client.getCurrentUsername.return_value='bot'
        return client

    @staticmethod
    def tool():
        return buildAsyncShuiyuanToolset().tools['read_shuiyuan_poll'].function

    def test_post_payload_passes_poll_summary(self):
        from agent.tools.AsyncShuiyuanToolset import _postPayload
        post={'post_number':12,'polls':[self.VISIBLE_POLL,{'nope':1},{'title':'x'}]}
        self.assertEqual(_postPayload(post)['polls'],[{'name':'poll','title':'方案选择'}])
        self.assertNotIn('polls',_postPayload({'post_number':13}))

    async def test_visible_results_and_flat_voter_list(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'post_number':12,'polls':[self.VISIBLE_POLL]}
        client.getPollVoters.return_value={'voters':[
            {'id':1,'username':'alice','name':'Alice','avatar_template':'x'},
            {'username':'bob'}]}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertEqual((p['name'],p['title'],p['type'],p['status']),('poll','方案选择','regular','open'))
        self.assertEqual(p['results_visibility'],'always')
        self.assertTrue(p['results_available'])
        self.assertEqual(p['voter_count'],100)
        self.assertEqual(p['options'][0],{'id':'opt-a','content':'方案 A','votes':60})
        self.assertEqual(p['voters'],['alice','bob'])
        self.assertTrue(p['voters_available']);self.assertTrue(p['voters_complete'])
        client.getPollVoters.assert_called_once_with(33,'poll',50,1)

    async def test_hidden_results_are_null_and_voters_stay_hidden(self):
        poll={**self.VISIBLE_POLL,'results':'on_vote','voters':100,
              'options':[{'id':'opt-a','html':'A'},{'id':'opt-b','html':'B'}]}
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[poll]}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertFalse(p['results_available'])
        self.assertEqual([o['votes'] for o in p['options']],[None,None])
        self.assertFalse(p['voters_available'])
        self.assertNotIn('voters',p);self.assertNotIn('voters_complete',p)
        client.getPollVoters.assert_not_called()

    async def test_group_restricted_poll_has_no_voter_list(self):
        poll={k:v for k,v in self.VISIBLE_POLL.items() if k!='public'}
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[poll]}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        self.assertFalse(result['polls'][0]['voters_available'])
        client.getPollVoters.assert_not_called()

    async def test_multi_choice_grouped_voters(self):
        poll={'name':'poll','title':None,'type':'multiple','status':'open','results':'always',
              'public':True,'voters':2,
              'options':[{'id':'a','html':'A','votes':2},{'id':'b','html':'B','votes':1}]}
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[poll]}
        client.getPollVoters.return_value={'voters':{'a':[{'username':'alice'},{'username':'carol'}],
                                                     'b':[{'username':'bob'}]}}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        options=result['polls'][0]['options']
        self.assertEqual(options[0]['voters'],['alice','carol'])
        self.assertEqual(options[1]['voters'],['bob'])

    async def test_ranked_voters_are_usernames_and_outcome_passes_through(self):
        poll={'name':'poll','type':'ranked_choice','status':'closed','results':'always',
              'public':True,'voters':2,'ranked_choice_outcome':{'winner':'opt-a'},
              'options':[{'id':'opt-a','html':'A','votes':2}]}
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[poll]}
        client.getPollVoters.return_value={'voters':{'opt-a':[{'1':{'username':'alice'}},
                                                              {'2':{'username':'bob'}}]}}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertEqual(p['ranked_choice_outcome'],{'winner':'opt-a'})
        self.assertEqual(p['options'][0]['voters'],['alice','bob'])

    async def test_unknown_poll_name_lists_available(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[self.VISIBLE_POLL,{'name':'poll2','options':[]}]}
        with self.assertRaisesRegex(ToolFailed,'poll2'):
            await self.tool()(self.context(client),42,12,poll_name='nope')
        client.getPollVoters.assert_not_called()

    async def test_post_without_polls_returns_empty(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[]}
        result=json.loads(await self.tool()(self.context(client),42,12))
        self.assertEqual(result['polls'],[])

    async def test_voters_failure_is_error_not_empty(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[self.VISIBLE_POLL]}
        client.getPollVoters.side_effect=ShuiyuanApiError('boom',500)
        with self.assertRaises(ToolFailed):
            await self.tool()(self.context(client),42,12,include_voter_list=True)

    async def test_unknown_voter_digest_is_error(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[{**self.VISIBLE_POLL,'type':'multiple'}]}
        client.getPollVoters.return_value={'voters':{'zzz':[{'username':'x'}]}}
        with self.assertRaises(ToolFailed):
            await self.tool()(self.context(client),42,12,include_voter_list=True)

    async def test_voter_pagination_until_short_page(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[self.VISIBLE_POLL]}
        def voters(post_id,name,limit,page):
            return {'voters':[{'username':f'u{page}-{i}'} for i in range(limit if page==1 else 2)]}
        client.getPollVoters.side_effect=voters
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertEqual(len(p['voters']),52)
        self.assertTrue(p['voters_complete'])
        self.assertEqual(client.getPollVoters.call_args_list[-1].args,(33,'poll',50,2))

    async def test_voters_page_past_end_returns_null_and_stops(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[self.VISIBLE_POLL]}
        def voters(post_id,name,limit,page):
            if page==1:
                return {'voters':[{'username':f'u{i}'} for i in range(50)]}
            return {'voters':None}
        client.getPollVoters.side_effect=voters
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertEqual(len(p['voters']),50)
        self.assertTrue(p['voters_complete'])
        self.assertEqual(client.getPollVoters.call_count,2)

    async def test_zero_voters_null_first_page_is_empty_not_error(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[self.VISIBLE_POLL]}
        client.getPollVoters.return_value={'voters':None}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertEqual(p['voters'],[])
        self.assertTrue(p['voters_complete'])
        client.getPollVoters.assert_called_once_with(33,'poll',50,1)

    async def test_voter_page_cap_marks_incomplete(self):
        client=self.client()
        client.resolvePost.return_value={'id':33,'polls':[self.VISIBLE_POLL]}
        client.getPollVoters.side_effect=lambda *a:{'voters':[{'username':f'u{i}'} for i in range(50)]}
        result=json.loads(await self.tool()(self.context(client),42,12,include_voter_list=True))
        p=result['polls'][0]
        self.assertEqual(len(p['voters']),2000)
        self.assertFalse(p['voters_complete'])
        self.assertEqual(client.getPollVoters.call_count,40)
