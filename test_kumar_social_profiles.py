"""Profile updates and asynchronous topic-aware character replies."""
import os
os.environ.setdefault("KUMREDDIT_NPC_ENABLED", "1")  # тесты проверяют генерацию NPC
import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from test_kumar_gameplay import B, signed
from test_kumar_fun import PNG
from kumar_gameplay import RuleError
from kumar_social import Kumreddit, contextual_reply, generate_due_replies
from kumar_webapp import KumarWebApi, RateLimiter, dispatch


class SocialProfilesTests(unittest.TestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY={}
        self.clock=datetime(2026,11,18,12,tzinfo=timezone.utc)
        p=patch.object(B,'now_local',side_effect=lambda:self.clock);p.start();self.addCleanup(p.stop)
        for uid in (1,2):B.get_user_economy(uid,f'Игрок {uid}')
        self.game=Kumreddit(B);self.game.seed()

    def post(self):
        self.game.act(1,'post',{'title':'Пора менять машину','text':'После смены хочу купить Бумер, но сколько откладывать на ремонт?'})
        p=self.game.data['posts'][-1];p['replies']['next']=self.game.now
        return p

    def test_profile_save_public_read_roundtrip_and_owned_edits(self):
        self.game.act(1,'edit_profile',{'target':'p:2','bio':'Живу у кебабной','status':'на урлопе','avatar':PNG})
        profile=self.game.view(2,'p:1')['profile']
        self.assertEqual((profile['bio'],profile['status']),('Живу у кебабной','на урлопе'))
        self.assertEqual(profile['avatar_photo']['data'],PNG)
        self.assertEqual(self.game.account('p:2')['bio'],'Игрок района')
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY));self.game=Kumreddit(B)
        self.assertEqual(self.game.account('p:1')['avatar_photo']['data'],PNG)
        self.game.act(1,'edit_profile',{'bio':'Обновил','status':None})
        self.assertEqual(self.game.account('p:1')['status'],'на урлопе')
        self.assertEqual(self.game.account('p:1')['avatar_photo']['data'],PNG)
        self.game.act(1,'edit_profile',{'bio':'','remove_avatar':True})
        self.assertEqual(self.game.account('p:1')['bio'],'Игрок района')
        self.assertIsNone(self.game.account('p:1')['avatar_photo'])
        self.clock+=timedelta(days=1,seconds=1)
        self.assertLess(self.game.data['statuses']['p:1']['until'],self.game.now)

    def test_invalid_profile_is_atomic(self):
        self.game.act(1,'edit_profile',{'bio':'До','status':'на работе','avatar':PNG})
        for body in ({'bio':'x'*301,'remove_avatar':True}, {'bio':'После','avatar':'broken'}, {'bio':'После','status':'invalid'}):
            with self.assertRaises(RuleError):self.game.act(1,'edit_profile',body)
            self.assertEqual(self.game.account('p:1')['bio'],'До')
            self.assertIsNotNone(self.game.account('p:1')['avatar_photo'])
            self.assertEqual(self.game.account('p:1')['status'],'на работе')

    def test_signed_api_profile_edit_cannot_impersonate(self):
        async def run():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                _,r=await dispatch(KumarWebApi(B),RateLimiter(),'POST','kumreddit',signed(2),{'action':'edit_profile','target':'p:1','bio':'Игрок 2'})
                self.assertTrue(r['ok'])
                self.assertEqual(self.game.account('p:1')['bio'],'Игрок района')
                self.assertEqual(self.game.account('p:2')['bio'],'Игрок 2')
        asyncio.run(run())

    def test_fallback_uses_post_topic_avoids_existing_reply(self):
        p=self.post();p['title']='Машина';p['text']='Купил машину и думаю о ремонте'
        choices=set()
        for _ in range(3):
            answer=self.game.fallback_reply(p);choices.add(answer)
            p['comments'].append({'text':answer})
        self.assertEqual(len(choices),3)
        self.assertTrue(all(any(term in x.lower() for term in ('машин','тачк','ремонт')) for x in choices))
        p['title']='Фестиваль фонариков';p['text']='Собираемся на фестиваль в парке'
        self.assertIn('фестивал',self.game.fallback_reply(p).lower())

    def test_model_gets_post_context_previous_replies_and_fallback(self):
        async def run():
            p=self.post();p['comments'].append({'text':'Бери Бумер'})
            generate=AsyncMock(return_value=SimpleNamespace(text='Проверь состояние и запас на ремонт, тогда Бумер будет радовать.'))
            with patch.object(B,'ACTIVE_MODELS',['test-model']),patch.object(B,'LAST_WORKING_MODEL',None),patch.object(B,'GEMINI_API_KEY','test'),patch.object(B.ai_client.aio.models,'generate_content',generate):
                result=await contextual_reply(B,p,p['replies']['authors'][0])
                self.assertIn('ремонт',result)
                prompt=generate.await_args.kwargs['contents']
                self.assertIn('сколько откладывать на ремонт',prompt)
                self.assertIn('Бери Бумер',prompt)
                generate.return_value=SimpleNamespace(text='Бери Бумер')
                fallback=await contextual_reply(B,p,p['replies']['authors'][0])
                self.assertTrue(any(v in fallback.lower() for v in ('ремонт','машин','тачк')))
                generate.side_effect=TimeoutError()
                self.assertTrue(await contextual_reply(B,p,p['replies']['authors'][0]))
        asyncio.run(run())

    def test_worker_rechecks_deleted_or_hidden_post_after_await_and_lock(self):
        async def run():
            p=self.post();entered=asyncio.Event();release=asyncio.Event()
            async def model(**kwargs):
                entered.set();await release.wait();return SimpleNamespace(text='Хорошая машина, проверь ремонт перед покупкой.')
            generate=AsyncMock(side_effect=model)
            with patch.object(B,'ACTIVE_MODELS',['test-model']),patch.object(B,'LAST_WORKING_MODEL',None),patch.object(B,'GEMINI_API_KEY','test'),patch.object(B.ai_client.aio.models,'generate_content',generate),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock) as save:
                task=asyncio.create_task(generate_due_replies(B));await entered.wait()
                await generate_due_replies(B)
                p['hidden']=True;release.set();await task
                self.assertEqual(p['comments'],[]);save.assert_not_awaited()
                p['hidden']=False
                await generate_due_replies(B)
                self.assertEqual(len(p['comments']),1);save.assert_awaited_once()
                self.assertGreaterEqual(p['replies']['next']-self.game.now,1200)
                await generate_due_replies(B);self.assertEqual(len(p['comments']),1)
        asyncio.run(run())
