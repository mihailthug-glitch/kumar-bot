"""Persistent social graph, authenticated authorship and hourly generation regressions."""
import os
os.environ.setdefault("KUMREDDIT_NPC_ENABLED", "1")  # тесты проверяют генерацию NPC
import asyncio
import json
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from test_kumar_gameplay import B,signed
from kumar_gameplay import RuleError
from kumar_social import Kumreddit,generate_hour
from kumar_webapp import KumarWebApi,RateLimiter,dispatch

class KumredditTests(unittest.TestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY={}
        self.clock=datetime(2026,11,18,12,tzinfo=timezone.utc)
        p=patch.object(B,'now_local',side_effect=lambda:self.clock);p.start();self.addCleanup(p.stop)
        for uid in (1,2,3):B.get_user_economy(uid,f'Player {uid}')
        self.game=Kumreddit(B);self.game.seed()

    def post(self,uid=1):
        self.game.act(uid,'post',{'title':'После смены','text':'Взял урлоп, всем привет!','author':'p:3','generated':True})
        return self.game.data['posts'][-1]

    def test_authority_comments_replies_and_input_guards(self):
        post=self.post()
        self.assertEqual((post['author'],post['generated']),('p:1',False))
        for body in ({'title':'','text':'x'},{'title':'x','text':'x'*2001}):
            with self.assertRaises(RuleError):self.game.act(2,'post',body)
        with self.assertRaises(RuleError):self.post()
        self.game.act(2,'comment',{'id':post['id'],'text':'А я работаю'})
        comment=post['comments'][0]
        self.game.act(3,'comment',{'id':post['id'],'text':'Держись','reply_to':comment['id']})
        self.assertEqual(post['comments'][1]['reply_to'],comment['id'])
        with self.assertRaises(RuleError):self.game.act(1,'comment',{'id':post['id'],'text':'x','reply_to':'missing'})
        with self.assertRaises(RuleError):self.game.act(2,'delete',{'id':post['id']})
        self.game.act(1,'delete',{'id':post['id']})
        with self.assertRaises(RuleError):self.game.post(post['id'])

    def test_likes_followers_recommendation_priority_and_restart(self):
        post=self.post(3)
        for _ in range(2):self.game.act(1,'like',{'id':post['id'],'enabled':True})
        self.assertEqual(post['likes'],['p:1'])
        self.assertEqual(self.game.view(1)['recommendations'][0]['id'],'p:3')
        for _ in range(2):self.game.act(1,'follow',{'target':'p:3','enabled':True})
        self.assertEqual(len(self.game.view(3)['profile']['followers']),1)
        self.assertEqual(self.game.view(1)['profile']['following_accounts'][0]['id'],'p:3')
        self.assertNotIn('p:3',[p['id'] for p in self.game.view(1)['recommendations']])
        with self.assertRaises(RuleError):self.game.act(1,'follow',{'target':'p:1','enabled':True})
        with self.assertRaises(RuleError):self.game.act(1,'follow',{'target':'p:999','enabled':True})
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
        self.assertEqual(Kumreddit(B).view(3)['profile']['followers'][0]['id'],'p:1')
        self.game.act(1,'follow',{'target':'p:3','enabled':False})
        self.assertEqual(self.game.view(3)['profile']['followers'],[])

    def test_virtual_profiles_wall_and_deletion_permissions(self):
        virtual=next(iter(self.game.data['virtual']))
        self.game.act(1,'wall',{'target':virtual,'text':'Привет, сосед!','author':'p:3'})
        wall=self.game.view(2,virtual)['profile']['wall'][0]
        self.assertEqual(wall['author']['id'],'p:1')
        with self.assertRaises(RuleError):self.game.act(2,'wall_delete',{'target':virtual,'id':wall['id']})
        self.game.act(1,'wall_delete',{'target':virtual,'id':wall['id']})
        self.assertEqual(self.game.view(1,virtual)['profile']['wall'],[])
        self.clock+=timedelta(seconds=15)
        self.game.act(1,'wall',{'target':'p:2','text':'Хорошей смены'})
        entry=self.game.view(2)['profile']['wall'][0]
        self.game.act(2,'wall_delete',{'target':'p:2','id':entry['id']})
        self.game.act(1,'follow',{'target':virtual,'enabled':True})
        self.assertTrue(self.game.view(1,virtual)['profile']['virtual'])
        self.assertEqual(self.game.view(1,virtual)['profile']['followers'][0]['id'],'p:1')

    def test_hour_boundary_fallback_two_to_five_distinct_users_and_reload(self):
        async def run():
            with patch.object(B,'ACTIVE_MODELS',[]),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                self.assertTrue(await generate_hour(B));self.assertFalse(await generate_hour(B))
                post=self.game.data['posts'][0]
                self.assertTrue(2<=len(post['comments'])<=5)
                authors=[post['author']]+[c['author'] for c in post['comments']]
                self.assertEqual(len(set(authors)),len(authors))
                self.assertEqual(post['source'],'scenario')
                B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
                self.clock+=timedelta(seconds=3599)
                self.assertFalse(await generate_hour(B))
                self.clock+=timedelta(seconds=1)
                self.assertTrue(await generate_hour(B))
                self.clock+=timedelta(days=20)
                self.assertTrue(await generate_hour(B))
                self.assertEqual(len(self.game.data['posts']),3) # no offline backlog flood
        asyncio.run(run())

    def test_gemini_generation_and_concurrent_readers_exactly_once(self):
        async def run():
            entered,release=asyncio.Event(),asyncio.Event()
            async def generated(**kwargs):
                self.assertEqual(kwargs['model'],'synthetic-model')
                self.assertNotIn('Player 1',kwargs['contents'])
                entered.set();await release.wait()
                return SimpleNamespace(text=json.dumps({'title':'Новая тема','text':'После смены иду домой','comments':['Отдыхай','До завтра']}))
            sender=AsyncMock(side_effect=generated)
            with patch.object(B,'ACTIVE_MODELS',['synthetic-model']),patch.object(B,'LAST_WORKING_MODEL',None),patch.object(B,'GEMINI_API_KEY','synthetic'),patch.object(B.ai_client.aio.models,'generate_content',sender),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                task=asyncio.create_task(generate_hour(B));await entered.wait()
                self.assertFalse(await generate_hour(B))
                release.set();self.assertTrue(await task)
                self.assertEqual(sender.await_count,1)
                self.assertEqual(self.game.data['posts'][0]['source'],'ai')
        asyncio.run(run())

    def test_bad_provider_payload_and_timeout_fall_back(self):
        async def run():
            for response in ('not-json','[]',json.dumps({'title':'x','text':'y','comments':['only one']})):
                with patch.object(B,'ACTIVE_MODELS',['synthetic-model']),patch.object(B,'LAST_WORKING_MODEL',None),patch.object(B,'GEMINI_API_KEY','synthetic'),patch.object(B.ai_client.aio.models,'generate_content',new_callable=AsyncMock,return_value=SimpleNamespace(text=response)),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                    self.assertTrue(await generate_hour(B))
                    self.assertEqual(self.game.data['posts'][-1]['source'],'scenario')
                    self.clock+=timedelta(hours=1)
            with patch.object(B,'ACTIVE_MODELS',['synthetic-model']),patch.object(B,'LAST_WORKING_MODEL',None),patch.object(B,'GEMINI_API_KEY','synthetic'),patch.object(B.ai_client.aio.models,'generate_content',new_callable=AsyncMock,side_effect=TimeoutError),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                self.assertTrue(await generate_hour(B))
                self.assertEqual(self.game.data['posts'][-1]['source'],'scenario')
        asyncio.run(run())

    def test_generated_retention_preserves_player_posts(self):
        post=self.post()
        for i in range(125):self.game.publish_generated({'title':'Тема','text':'История','comments':['Раз','Два']},i,'scenario')
        self.assertEqual(len(self.game.data['posts']),121)
        self.assertIs(self.game.post(post['id']),post)
        packed=self.game.view(1)
        self.assertNotIn('likes',packed['profile']['posts'][0]['comments'])
        self.assertEqual(len(packed['profile']['posts']),1)

    def test_signed_api_identity_shared_view_and_real_local_storage(self):
        async def run():
            api=KumarWebApi(B)
            with patch.object(B,'ACTIVE_MODELS',[]),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                _,r=await dispatch(api,RateLimiter(),'POST','kumreddit',signed(1),{'action':'post','title':'Мой пост','text':'Привет <script>alert(1)</script>','author':'p:2'})
                self.assertTrue(r['ok']);self.assertEqual(r['social']['profile']['posts'][0]['author']['id'],'p:1')
                post=r['social']['profile']['posts'][0]
                _,r=await dispatch(api,RateLimiter(),'POST','kumreddit',signed(2),{'action':'like','id':post['id'],'enabled':True})
                self.assertTrue(r['ok']);self.assertEqual(r['social']['profile']['posts'][0]['likes'],1)
                status,r=await dispatch(api,RateLimiter(),'GET','kumreddit',signed(3),{})
                self.assertEqual(status,200);self.assertTrue(any(p['id']==post['id'] for p in r['feed']))
                self.assertEqual((await dispatch(api,RateLimiter(),'POST','kumreddit','',{'action':'post'}))[0],401)
            with tempfile.TemporaryDirectory() as folder,patch.object(B,'MEMORY_FILE',str(Path(folder)/'memory.json')),patch.object(B,'UPSTASH_URL',''),patch.object(B,'UPSTASH_TOKEN',''),patch.object(B,'chat_history',{}),patch.object(B,'_LAST_SAVED_HASH',None):
                await B.save_memory_to_storage(reason='Kumreddit')
                B.LONG_TERM_MEMORY=json.loads(Path(B.MEMORY_FILE).read_text())
                self.assertEqual(Kumreddit(B).post(post['id'])['likes'],['p:2'])
                self.assertIn('<script>',Kumreddit(B).post(post['id'])['text'])
        asyncio.run(run())
