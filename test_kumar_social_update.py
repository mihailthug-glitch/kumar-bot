"""Community rules at economy, privacy, persistence and authenticated API boundaries."""
import os
os.environ.setdefault("KUMREDDIT_NPC_ENABLED", "1")  # тесты проверяют генерацию NPC
import asyncio
import json
import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch
import test_kumar_social as social_tests
from test_kumar_gameplay import B, signed
from kumar_social import Kumreddit, deliver_notifications
from kumar_gameplay import RuleError
from kumar_webapp import KumarWebApi, RateLimiter, dispatch


class CommunityTests(unittest.TestCase):
    def setUp(self):
        social_tests.KumredditTests.setUp(self)
        for uid in (1,2,3):
            B.get_user_economy(uid).update(balance=10000,authority=10000)

    def make_post(self, uid=1, content='История района', **extra):
        self.game.act(uid,'post',{'title':'Район','text':content,**extra})
        return self.game.data['posts'][-1]

    def vote(self, uid, p, action='like', enabled=True):
        self.game.act(uid,action,{'id':p['id'],'enabled':enabled})

    def test_vote_first_cast_only_and_floor_across_restart(self):
        p=self.make_post();e=B.get_user_economy(1);e['authority']=10
        self.vote(2,p);self.assertEqual(e['authority'],160)
        self.assertEqual(e['balance'],10500)
        for action,enabled in [('like',True),('like',False),('dislike',True),('like',True)]:self.vote(2,p,action,enabled)
        self.assertEqual(e['authority'],160)
        self.assertEqual(e['balance'],10500)
        self.assertEqual((p['likes'],p['dislikes']),(['p:2'],[]))
        self.vote(1,p);self.assertEqual(e['authority'],160)
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY));self.game=Kumreddit(B)
        self.vote(2,self.game.post(p['id']),'dislike')
        self.assertEqual(B.get_user_economy(1)['authority'],160)
        p=self.make_post(3);B.get_user_economy(3)['authority']=0
        self.vote(2,p,'dislike');self.assertEqual(B.get_user_economy(3)['authority'],0)

    def test_pair_budget_and_post_hour_limit_survive_deletion(self):
        e=B.get_user_economy(1);e['authority']=10
        for i in range(5):
            p=self.make_post(content=str(i));self.vote(2,p);self.clock+=timedelta(seconds=61)
        self.assertEqual(e['authority'],460)
        self.game.act(1,'delete',{'id':p['id']})
        with self.assertRaises(RuleError):self.make_post(content='шестой')
        self.clock+=timedelta(hours=1)
        with self.assertRaises(RuleError):self.make_post(content='  0  ')
        self.make_post(content='новый')

    def test_daily_incoming_outgoing_budgets(self):
        for uid in range(4,27):B.get_user_economy(uid,f'Player {uid}')
        p=self.make_post();e=B.get_user_economy(1);e['authority']=50
        for uid in range(2,24):self.vote(uid,p)
        self.assertEqual(e['authority'],3050)
        self.clock+=timedelta(days=1);self.vote(24,p);self.assertEqual(e['authority'],3200)
        for uid in range(2,24):
            p=self.make_post(uid,content=f'text {uid}');self.vote(25,p)
        self.assertEqual(self.game.data['vote_budget']['counts']['p:25'],20)

    def test_anonymous_does_not_leak_through_feed_profile_actions_or_following(self):
        B.get_user_economy(1)['balance']=3000
        p=self.make_post(anonymous=True)
        self.assertEqual(B.get_user_economy(1)['balance'],500)
        self.assertEqual(B.get_user_economy(1)['authority'],7500)
        packed=self.game.view(2)['feed'][0]
        self.assertEqual(packed['author']['id'],'')
        self.assertNotIn('awards',packed)
        self.assertEqual(self.game.data['interactions'].get('p:2',{}),{})
        self.assertEqual(self.game.view(2,'p:1')['profile']['post_count'],0)
        self.assertEqual(self.game.view(1)['profile']['post_count'],1)
        self.assertEqual(self.game.act(2,'like',{'id':p['id'],'enabled':True}),'p:2')
        self.game.act(2,'follow',{'target':'p:1','enabled':True})
        self.assertEqual(self.game.view(2,mode='following')['feed'],[])
        self.assertEqual(self.game.view(2,mode='authors')['authors'],[])
        with self.assertRaises(RuleError):self.make_post(3,anonymous='true')

    def test_moderation_permissions_unique_reporters_restore_and_mark_expiry(self):
        p=self.make_post();B.get_user_economy(1)['authority']=0
        for uid in range(4,8):B.get_user_economy(uid,f'Player {uid}')
        for uid in range(2,6):self.game.act(uid,'report',{'id':p['id'],'reason':'Спам'})
        self.assertTrue(p['hidden']);self.assertTrue(self.game.account('p:1')['black_mark'])
        self.assertEqual(self.game.view(2)['feed'],[])
        with self.assertRaises(RuleError):self.game.view(2,pid=p['id'])
        r=self.game.data['reports'][0]
        with self.assertRaises(RuleError):self.game.act(2,'moderate',{'report':r['id'],'decision':'remove'})
        with patch.object(B,'is_admin',side_effect=lambda u:u==7):
            self.assertEqual(len(self.game.view(7,mode='moderation')['reports']),4)
            self.game.act(7,'moderate',{'report':r['id'],'decision':'dismiss'})
        self.assertFalse(p['hidden']);self.assertFalse(self.game.account('p:1')['black_mark'])
        self.clock+=timedelta(days=1)
        for uid in range(2,6):self.game.act(uid,'report_user',{'target':'p:1','reason':'Новая жалоба'})
        self.assertTrue(self.game.account('p:1')['black_mark'])
        self.clock+=timedelta(days=7,seconds=1)
        self.assertFalse(self.game.account('p:1')['black_mark'])

    def test_high_authority_report_threshold_and_duplicate_guard(self):
        p=self.make_post();B.get_user_economy(1)['authority']=9000
        for uid in range(4,12):B.get_user_economy(uid,f'Player {uid}')
        for uid in range(2,6):self.game.act(uid,'report',{'id':p['id'],'reason':'Спам'})
        self.assertFalse(p.get('hidden',False))
        self.clock+=timedelta(seconds=61)
        with self.assertRaises(RuleError):self.game.act(2,'report',{'id':p['id'],'reason':'Повтор'})
        for uid in range(6,12):self.game.act(uid,'report',{'id':p['id'],'reason':'Спам'})
        self.assertTrue(p['hidden'])

    def test_feed_pages_cache_invalidation_rank_and_expiry(self):
        for i in range(23):
            self.make_post(uid=i%3+1,content=f'История {i}');self.clock+=timedelta(hours=1)
        first=self.game.view(1)
        cached=next(iter(B._kumreddit_cache.values()))
        second=self.game.view(1,page=1)
        self.assertIs(next(iter(B._kumreddit_cache.values())),cached)
        self.assertEqual(len(first['feed']),10)
        self.assertTrue(first['pagination']['has_next'])
        self.assertFalse(set(p['id'] for p in first['feed']) & set(p['id'] for p in second['feed']))
        self.assertEqual(self.game.view(1,page=2)['pagination']['total'],23)
        self.assertEqual(len(self.game.view(1,page=2)['feed']),3)
        p=self.game.data['posts'][0];self.vote(2,p)
        self.assertEqual(self.game.view(1,mode='week')['feed'][0]['id'],p['id'])
        self.clock+=timedelta(hours=2)
        self.assertNotIn(p['id'],[item['id'] for item in self.game.view(1,mode='day')['feed']])
        self.game.act(1,'follow',{'target':'p:2','enabled':True})
        self.assertTrue(all(p['author']['id']=='p:2' for p in self.game.view(1,mode='following')['feed']))
        B.get_user_economy(1)['balance']=3000
        self.game.act(1,'boost',{'id':p['id']})
        self.assertEqual(self.game.view(1)['feed'][0]['id'],p['id'])
        self.assertEqual(B.get_user_economy(1)['balance'],2700)
        with self.assertRaises(RuleError):self.game.act(1,'boost',{'id':p['id']})
        self.clock+=timedelta(hours=1,seconds=1)
        self.assertFalse(self.game.view(1,pid=p['id'])['detail']['boosted'])

    def test_comment_likes_pin_nested_threads_and_permissions(self):
        p=self.make_post();pid=p['id']
        self.game.act(2,'comment',{'id':pid,'text':'Первый'})
        c=p['comments'][0]
        self.game.act(3,'comment',{'id':pid,'text':'Ответ','reply_to':c['id']})
        for _ in range(2):self.game.act(3,'comment_like',{'id':pid,'comment':c['id'],'enabled':True})
        with self.assertRaises(RuleError):self.game.act(2,'pin',{'id':pid,'comment':c['id'],'enabled':True})
        self.game.act(1,'pin',{'id':pid,'comment':c['id'],'enabled':True})
        packed=self.game.view(3,pid=pid)['detail']['comments']
        self.assertEqual((packed[0]['likes'],packed[0]['pinned'],packed[1]['reply_to']),(1,True,c['id']))

    def test_status_expiry_and_preview(self):
        p=self.make_post(content='Ж'*151)
        self.game.act(1,'status',{'status':'на урлопе'})
        self.assertEqual(self.game.view(2,'p:1')['profile']['status'],'на урлопе')
        self.assertEqual(len(self.game.view(2)['feed'][0]['text']),150)
        self.assertEqual(self.game.view(2,pid=p['id'])['detail']['text'],'Ж'*151)
        self.clock+=timedelta(days=1,seconds=1)
        self.assertNotIn('until',self.game.view(2,'p:1')['profile'])
        self.assertIn(self.game.status('p:1'),self.game.view(1)['statuses'])

    def test_notifications_dedup_mentions_privacy_retry_and_storage(self):
        async def run():
            p=self.make_post(content='Привет @2 и @p:3',anonymous=True)
            self.vote(2,p);self.vote(2,p,'like',False);self.vote(2,p)
            self.game.act(2,'follow',{'target':'p:1','enabled':True})
            queue=self.game.data['outbox']
            self.assertEqual(len(queue),4)
            self.assertIn('Аноним',queue[0]['text']);self.assertNotIn('Player 1',queue[0]['text'])
            B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
            with patch.object(B.bot,'send_message',new_callable=AsyncMock,side_effect=RuntimeError('offline')),patch.object(B,'save_memory_to_storage',new_callable=AsyncMock) as save:
                await deliver_notifications(B)
                save.assert_awaited()
            self.assertTrue(all(x['attempts']==1 for x in self.game.data['outbox']))
            self.clock+=timedelta(minutes=3)
            with patch.object(B.bot,'send_message',new_callable=AsyncMock) as send,patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                await asyncio.gather(deliver_notifications(B),deliver_notifications(B))
                self.assertEqual(send.await_count,4)
            self.assertEqual(self.game.data['outbox'],[])
        asyncio.run(run())

    def test_signed_api_validation_precedes_spend_and_anonymous_identity(self):
        async def run():
            api=KumarWebApi(B);B.get_user_economy(1)['balance']=3000
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                _,r=await dispatch(api,RateLimiter(),'POST','kumreddit',signed(1),{'action':'post','title':'Пост','text':'Аноним','anonymous':True})
                self.assertTrue(r['ok']);p=self.game.data['posts'][0]
                _,r=await dispatch(api,RateLimiter(),'POST','kumreddit',signed(2),{'action':'like','id':p['id'],'enabled':True})
                self.assertEqual(r['social']['profile']['id'],'p:2')
                before=B.get_user_economy(1)['balance']
                _,r=await dispatch(api,RateLimiter(),'POST','kumreddit',signed(1),{'action':'boost','id':p['id'],'page':-1})
                self.assertFalse(r['ok']);self.assertEqual(B.get_user_economy(1)['balance'],before)
                own=self.make_post(2,content='Мой пост');p['hidden']=True
                B.get_user_economy(2)['balance']=3000
                _,r=await dispatch(api,RateLimiter(),'POST','kumreddit',signed(2),{'action':'boost','id':own['id'],'post_id':p['id']})
                self.assertFalse(r['ok']);self.assertEqual(B.get_user_economy(2)['balance'],3000)
        asyncio.run(run())

    def test_meme_winner_flair_is_settled_from_social_view_and_expires(self):
        from kumar_fun import DistrictFun
        from test_kumar_fun import PNG
        fun=DistrictFun(B)
        fun.act(1,'meme_submit',{'text':'Мем','image':PNG})
        fun.act(2,'meme_vote',{'id':fun.data['memes'][0]['id']})
        self.clock+=timedelta(days=7)
        self.assertTrue(self.game.view(1)['profile']['meme_flair'])
        self.clock+=timedelta(days=7)
        self.assertFalse(self.game.view(1)['profile']['meme_flair'])

    def test_photo_only_post_and_rejected_upload_do_not_spend(self):
        from test_kumar_fun import PNG
        p=self.make_post(content='',image=PNG)
        self.assertEqual(self.game.view(2,pid=p['id'])['detail']['photo']['data'],PNG)
        self.assertEqual(p['text'],'')
        self.clock+=timedelta(minutes=2)
        before=dict(B.get_user_economy(1))
        with self.assertRaises(RuleError):self.make_post(content='',image='not an image',anonymous=True)
        self.assertEqual(B.get_user_economy(1)['balance'],before['balance'])
        B.get_user_economy(1)['authority']=2499
        with self.assertRaises(RuleError):self.make_post(content='аноним',anonymous=True)
        self.assertEqual(B.get_user_economy(1)['balance'],before['balance'])

    def test_delayed_replies_persist_and_never_catch_up_in_a_burst(self):
        p=self.make_post();q=p['replies'];count=len(q['authors'])
        self.assertTrue(1<=count<=4)
        self.assertTrue(1200<=q['next']-self.game.now<=3000)
        self.assertFalse(self.game.process_replies())
        self.clock+=timedelta(days=1)
        p['hidden']=True
        self.assertFalse(self.game.process_replies())
        p['hidden']=False
        self.assertTrue(self.game.process_replies())
        self.assertEqual(len(p['comments']),1)
        self.assertFalse(self.game.process_replies())
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY));self.game=Kumreddit(B)
        p=self.game.post(p['id'])
        while p['replies']['authors']:
            previous=p['comments'][-1]['created']
            self.clock+=timedelta(seconds=p['replies']['next']-self.game.now)
            self.assertTrue(self.game.process_replies())
            self.assertTrue(1200<=p['comments'][-1]['created']-previous<=3000)
        self.assertEqual(len(p['comments']),count)
        self.assertEqual(len({c['author'] for c in p['comments']}),count)
        self.assertNotIn('replies',self.game.view(1,pid=p['id'])['detail'])

    def test_virtual_names_migrate_without_changing_identity(self):
        keys=list(self.game.data['virtual'])
        self.game.data['virtual'][keys[0]]['name']='СтарыйНик123'
        self.game.data['names_version']=1
        self.game.seed()
        self.assertEqual(list(self.game.data['virtual']),keys)
        self.assertEqual(self.game.account(keys[0])['name'],'Хапатель')
