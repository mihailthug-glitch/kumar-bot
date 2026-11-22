"""State, economy and surface regressions for persistent contacts (no providers)."""
import asyncio
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_kumar_gameplay import B, signed
from kumar_contacts import Contacts, NPCS, CAR_TIERS, garage, vehicle, maloy_active, sauce_bonus
from kumar_economy import reserve_zamut, zamut_authority, zamut_profit
from kumar_gameplay import RuleError
from kumar_webapp import KumarWebApi, RateLimiter, dispatch, ApiError


class ContactsTests(unittest.TestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY = {}
        B.ACTIVE_ZAMUTS.clear()
        B.POLICE_ENCOUNTERS.clear()
        B.USER_INPUT_STATE.clear()
        self.clock = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)
        self.clock_patch = patch.object(B, 'now_local', side_effect=lambda: self.clock)
        self.clock_patch.start()
        self.addCleanup(self.clock_patch.stop)
        self.game = Contacts(B)
        for uid in (1, 2, 3):
            B.get_user_economy(uid, f'Player {uid}').update(balance=100000, authority=10, reputation=100)
        self.e = B.get_user_economy(1)
        self.api = KumarWebApi(B)

    def advance(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def act(self, key, action, **body):
        return self.game.act(1, key, action, body)

    def callback(self, data, uid=1):
        return SimpleNamespace(from_user=SimpleNamespace(id=uid, first_name=f'Player {uid}'), data=data,
            answer=AsyncMock(), message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock(), chat=SimpleNamespace(id=uid)))

    def shop(self, worker=None):
        self.e['kebab_shop'] = {'owned': True, 'last_tick_ts': self.game.now, 'worker_id': worker,
            'wage_napas': 300 if worker else 0, 'wage_auth': 20 if worker else 0}
        return self.e['kebab_shop']

    def car(self):
        car = {'id': 'car_test', 'name': 'Спорткупе', 'rarity': 'Эпическая', 'wait': 1,
               'auth': 80, 'chance': 5, 'profit': 25, 'price': 50000, 'market_price': 60000}
        self.e['cars'] = [car]
        self.e['active_car'] = car['id']
        return car

    def test_memory_favors_chat_isolation_and_betrayal(self):
        self.act('sanya', 'help')
        c = self.game.contact(self.e, 'sanya')
        self.assertEqual((c['trust'], c['relation'], c['debt'], c['helped']), (30, 10, 500, 1))
        with self.assertRaises(RuleError): self.act('sanya', 'help')
        self.act('sanya', 'claim_debt')
        self.assertEqual(self.e['balance'], 100200)
        with self.assertRaises(RuleError): self.act('sanya', 'claim_debt')
        self.act('sanya', 'message', text='Я выручил тебя, помнишь?')
        self.assertIn('Помощей: 1', c['chat'][-1]['text'])
        self.assertEqual(self.game.contact(B.get_user_economy(2), 'sanya')['helped'], 0)
        self.advance(86400)
        self.act('sanya', 'betray')
        with self.assertRaises(RuleError): self.act('sanya', 'offer')
        B.LONG_TERM_MEMORY = json.loads(json.dumps(B.LONG_TERM_MEMORY))
        c = Contacts(B).view(1)['contacts'][0]
        self.assertEqual((c['helped'], c['betrayed'], c['trust'], c['relation']), (1, 1, 0, -30))
        self.assertTrue(any(x['who']=='player' and 'выручил' in x['text'] for x in c['chat']))
        self.act('sanya', 'message', text='Привет')
        self.assertIn('Помнишь, как ты со мной поступил', self.game.contact(B.get_user_economy(1),'sanya')['chat'][-1]['text'])

    def test_lifetime_memory_survives_chat_and_event_compaction(self):
        for _ in range(90):
            self.act('old','help')
            self.act('old','claim_debt')
            self.advance(86400)
        c=self.game.contact(self.e,'old')
        self.assertEqual((c['helped'],len(c['memory']),len(c['chat'])),(90,80,120))
        first_help=c['first_help']
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
        c=Contacts(B).contact(B.get_user_economy(1),'old')
        self.assertEqual((c['helped'],c['first_help']),(90,first_help))
        self.act('old','message',text='Ты помнишь мои дела?')
        self.assertIn('Помощей: 90',Contacts(B).contact(B.get_user_economy(1),'old')['chat'][-1]['text'])

    def test_loan_limits_partial_repay_due_penalty_once_reload(self):
        for amount in (0, -1, True, '50001', '1.2'):
            with self.assertRaises(RuleError): self.act('boroda', 'loan', amount=amount)
        self.act('boroda', 'loan', amount=50000)
        self.assertEqual(self.e['balance'], 150000)
        with self.assertRaises(RuleError): self.act('boroda', 'loan', amount=1)
        self.act('boroda', 'repay', amount=10000)
        self.advance(86399)
        self.game.settle(1)
        self.assertEqual(self.e['reputation'], 100)
        self.advance(1)
        self.game.settle(1)
        self.assertEqual((self.e['reputation'], self.e['authority']), (85, 10))
        B.LONG_TERM_MEMORY = json.loads(json.dumps(B.LONG_TERM_MEMORY))
        self.e = B.get_user_economy(1)
        self.game.settle_all()
        self.advance(86400)
        self.game.settle_all()
        self.assertEqual(self.e['reputation'], 85)
        self.assertEqual(self.e['boroda_loan']['remaining'], 40000)
        self.assertEqual(self.game.contact(self.e,'boroda')['defaults'], 1)
        with self.assertRaises(RuleError): self.act('boroda', 'repay', amount=40001)
        self.act('boroda', 'repay')
        self.assertEqual(self.e['boroda_loan']['remaining'], 0)
        with self.assertRaises(RuleError): self.act('boroda', 'loan', amount=1)

    def test_on_time_credit_no_trust_farming_and_insufficient_balance(self):
        for _ in range(3):
            self.act('boroda', 'loan', amount=100)
            self.act('boroda', 'repay')
        self.assertEqual(self.game.contact(self.e,'boroda')['trust'], 25)
        self.act('boroda', 'loan', amount=100)
        self.e['balance'] = 0
        with self.assertRaises(RuleError): self.act('boroda', 'repay')
        self.assertEqual(self.e['boroda_loan']['remaining'], 100)

    def test_offer_delay_random_stats_below_market_and_replay(self):
        self.act('sanya', 'help')
        with self.assertRaises(RuleError): self.act('sanya', 'offer')
        self.advance(172800)
        with patch('kumar_contacts.RNG.choices', return_value=[CAR_TIERS[3]]), patch('kumar_contacts.RNG.randint', side_effect=lambda lo,hi:lo):
            view = self.game.view(1)  # the follow-up is generated without redoing the help
        c = self.game.contact(self.e, 'sanya')
        offer = dict(c['offer'])
        self.assertEqual(offer['rarity'], 'Легендарная')
        self.assertLess(offer['price'], offer['market_price'])
        self.assertEqual(offer['price'], offer['market_price']*85//100)
        self.act('sanya', 'offer')
        self.assertEqual(c['offer'], offer)
        with self.assertRaises(RuleError): self.game.act(2, 'sanya', 'buy_car', {'id':offer['id']})
        before = self.e['balance']
        self.act('sanya', 'buy_car', id=offer['id'])
        self.assertEqual(self.e['balance'], before-offer['price'])
        self.assertEqual(vehicle(self.e)['id'], offer['id'])
        self.assertIn('Суперспорт', B.format_items_list(self.e['items'],self.e))
        self.assertIn('Суперспорт', B.render_inventory_view(SimpleNamespace(id=1,first_name='P'))[0])
        with self.assertRaises(RuleError): self.act('sanya','buy_car',id=offer['id'])
        self.assertEqual(len(self.e['cars']),1)
        B.LONG_TERM_MEMORY = json.loads(json.dumps(B.LONG_TERM_MEMORY))
        self.assertEqual(vehicle(B.get_user_economy(1))['profit'],offer['profit'])
        self.assertEqual(self.game.view(1)['contacts'][0]['offer'],None)
        self.advance(86400)
        self.game.view(1)
        self.assertIsNotNone(self.game.contact(B.get_user_economy(1),'sanya')['offer'])

    def test_selected_vehicle_bonuses_and_breakdown_boundary(self):
        car=self.car()
        self.e['items']=['boomer','lucky_chain']
        self.assertEqual(B.get_zamut_wait_seconds(self.e['items'],self.e),1)
        self.assertEqual(B.get_zamut_win_chance(self.e['items'],self.e),80)
        self.assertEqual(zamut_authority(self.e['items'],self.e),85)
        self.assertEqual(zamut_profit(200,self.e),250)
        with patch('kumar_contacts.RNG.random',return_value=.03):self.assertEqual(self.game.departure(1),'')
        with patch('kumar_contacts.RNG.random',return_value=.029999):self.assertIn('сломалась',self.game.departure(1))
        with patch('kumar_contacts.RNG.random') as rng:
            self.assertIn('сломана',self.game.departure(1));rng.assert_not_called()
        self.assertEqual(garage(self.e)[-1]['broken'],True)
        self.e['balance']=999
        with self.assertRaises(RuleError):self.act('sanya','repair',car=car['id'])
        self.e['balance']=1000
        self.act('sanya','repair',car=car['id'])
        self.assertFalse(vehicle(self.e)['broken']);self.assertEqual(self.e['balance'],0)
        with self.assertRaises(RuleError):self.act('sanya','repair',car=car['id'])
        self.act('sanya','equip',car='walk')
        self.assertIsNone(vehicle(self.e))
        self.assertEqual(zamut_authority(self.e['items'],self.e),30)
        self.assertFalse(reserve_zamut(self.e,100));self.assertEqual(self.e['zamut_ready_ts'],103)
        B.ACTIVE_ZAMUTS.add(1)
        with self.assertRaises(RuleError):self.act('sanya','equip',car=car['id'])

    def test_breakdown_no_charge_and_custom_payout_chat_api(self):
        async def run():
            self.e['items']=['boomer']
            cb=self.callback('shop:zamut')
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock), patch('kumar_contacts.RNG.random',return_value=0):
                result=await self.api.act_zamut({'id':1},{})
                self.assertEqual(result['outcome'],'breakdown');self.assertEqual(self.e['balance'],100000)
                self.e['broken_cars']=[];self.e['zamut_ready_ts']=0
                await B.shop_callback_handler(cb)
                self.assertEqual(self.e['balance'],100000)
                self.assertIn('сломалась',cb.message.edit_text.await_args.args[0])
            self.e['broken_cars']=[];self.car()
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock),patch.object(B,'get_zamut_wait_seconds',return_value=0),patch.object(B,'add_quest_progress',return_value=''),patch('kumar_contacts.RNG.random',return_value=1),patch('random.random',return_value=.99),patch('random.randint',return_value=200):
                for surface in ('api','bot'):
                    self.e.update(balance=100000,authority=10,zamut_ready_ts=0)
                    if surface=='api':r=await self.api.act_zamut({'id':1},{})
                    else:await B.shop_callback_handler(cb)
                    self.assertEqual((self.e['balance'],self.e['authority']),(100190,90))
            self.assertNotIn(1,B.ACTIVE_ZAMUTS)
        asyncio.run(run())

    def test_sauce_offline_five_hours_and_worker_unchanged(self):
        biz=self.shop(worker=2)
        worker=B.get_user_economy(2)
        self.act('ramil','sauce')
        with self.assertRaises(RuleError):self.act('ramil','sauce')
        self.assertEqual((self.api.snapshot({'id':1})['kebab_shop']['napas'],self.api.snapshot({'id':1})['kebab_shop']['auth']),(910,104))
        self.assertEqual(B.get_kebab_owner_hourly_yield(biz),(910,104))
        self.assertIn('+910',B.render_kebab_shop_view(SimpleNamespace(id=1,first_name='P'))[0])
        self.advance(36000)
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
        self.e=B.get_user_economy(1);worker=B.get_user_economy(2)
        self.assertTrue(B.accrue_kebab_shops())
        self.assertEqual(self.e['balance'],99500+700*10+210*5)
        self.assertEqual(self.e['authority'],10+80*10+24*5)
        self.assertEqual((worker['balance'],worker['authority']),(103000,210))
        self.assertFalse(B.accrue_kebab_shops())
        self.assertEqual(self.e['kebab_shop']['sauce_windows'],[])
        self.assertEqual(self.api.snapshot({'id':1})['kebab_shop']['napas'],700)

    def test_sauce_partial_interval_and_fraction_carry(self):
        biz=self.shop()
        self.advance(1800)
        self.act('ramil','sauce')
        self.advance(6*3600)
        B.accrue_kebab_shops()
        # Six full hours at normal yield; exactly five hours at +30%, no retroactive boost.
        self.assertEqual((self.e['balance'],self.e['authority']),(99500+6000+1500,10+600+150))
        one={'sauce_windows':[[0,3600]]}
        parts={'sauce_windows':[[0,3600]]}
        whole=sauce_bonus(one,0,3600,(7,1))
        total=[0,0]
        for i in range(3600):
            for k,v in enumerate(sauce_bonus(parts,i,i+1,(7,1))):total[k]+=v
        self.assertEqual(tuple(total),whole)
        self.assertEqual(parts['sauce_carry'],one['sauce_carry'])

    def test_maloy_exact_hours_restart_and_rehire(self):
        self.act('maloy','hire')
        with self.assertRaises(RuleError):self.act('maloy','hire')
        self.advance(3599);self.game.settle(1)
        self.assertEqual(self.e['balance'],91000)
        self.advance(1);self.game.settle(1)
        self.assertEqual((self.e['balance'],self.e['authority']),(92500,185))
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
        self.e=B.get_user_economy(1)
        self.advance(20*3600)
        self.game.settle_all();self.game.settle_all()
        self.assertEqual((self.e['balance'],self.e['authority']),(106000,1760))
        self.assertFalse(maloy_active(self.e,self.game.now))
        self.act('maloy','hire')
        self.assertEqual(self.e['balance'],97000)
        self.assertEqual(self.e['maloy_contract']['paid'],0)

    def test_jobs_timers_failures_replays_and_persistent_consequences(self):
        self.act('boroda','job_start',job='robbery')
        c=self.game.contact(self.e,'boroda');job=dict(c['job'])
        with self.assertRaises(RuleError):self.act('boroda','job_claim',id=job['id'])
        with self.assertRaises(RuleError):self.act('boroda','job_start',job='collect')
        self.advance(1200)
        B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY));self.e=B.get_user_economy(1)
        with patch('kumar_contacts.RNG.random',return_value=0):self.act('boroda','job_claim',id=job['id'])
        self.assertEqual((self.e['balance'],self.e['authority']),(106000,360))
        with self.assertRaises(RuleError):self.act('boroda','job_claim',id=job['id'])
        with self.assertRaises(RuleError):self.act('boroda','job_start',job='robbery')
        self.act('boroda','job_start',job='collect')
        job=self.game.contact(self.e,'boroda')['job']
        self.advance(600)
        self.e['balance']=15
        with patch('kumar_contacts.RNG.random',return_value=1):self.act('boroda','job_claim',id=job['id'])
        self.assertEqual(self.e['balance'],0)
        self.assertEqual(self.game.contact(self.e,'boroda')['completed'],1)
        self.assertEqual(self.game.contact(self.e,'boroda')['betrayed'],0)
        with self.assertRaises(RuleError):self.act('sanya','job_start',job='cargo')
        with self.assertRaises(RuleError):self.act('old','job_start',job='relic')

    def test_delegated_duel_permissions_conservation_and_expiry(self):
        async def run():
            now=time.time()
            B.ACTIVE_DUELS['test']={'challenger_id':2,'target_id':1,'challenger_name':'P2','target_name':'P1','bet':500,'created_ts':now}
            self.e['items']=['bat']
            with self.assertRaises(ApiError):await self.api.act_duel({'id':1},{'action':'delegate','id':'test'})
            self.act('maloy','hire')
            with self.assertRaises(ApiError):await self.api.act_duel({'id':3},{'action':'delegate','id':'test'})
            before=self.e['balance']+B.get_user_economy(2)['balance']
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock),patch('random.random',return_value=.495):
                result=await self.api.act_duel({'id':1},{'action':'delegate','id':'test'})
            # Maloy does not inherit target's bat: challenger wins at .495 against .50.
            self.assertIn('Малой',result['msg'])
            self.assertEqual(B.get_user_economy(2)['balance'],100500)
            self.assertEqual(self.e['balance'],90500)
            self.assertEqual(self.e['balance']+B.get_user_economy(2)['balance'],before)
            self.assertEqual(self.e['authority']+B.get_user_economy(2)['authority'],20)
            with self.assertRaises(ApiError):await self.api.act_duel({'id':1},{'action':'delegate','id':'test'})
            B.ACTIVE_DUELS['win']={'challenger_id':2,'target_id':1,'challenger_name':'P2','target_name':'P1','bet':500,'created_ts':time.time()}
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock),patch('random.random',return_value=.99):
                result=await self.api.act_duel({'id':1},{'action':'delegate','id':'win'})
            self.assertNotIn('со складной битой',result['msg'])
            self.assertEqual(self.e['duels_won'],1)
            self.advance(36000)
            with self.assertRaises(ApiError):await self.api.act_duel({'id':1},{'action':'delegate','id':'test'})
        asyncio.run(run())

    def test_signed_api_private_conversation_and_bot_input_share(self):
        async def run():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                _,r=await dispatch(self.api,RateLimiter(),'POST','contacts',signed(1),{'npc':'old','action':'message','text':'Наш личный разговор <script>'})
                self.assertTrue(r['ok'])
                _,other=await dispatch(self.api,RateLimiter(),'GET','contacts',signed(2),{})
                self.assertNotIn('Наш личный разговор',json.dumps(other,ensure_ascii=False))
                self.assertEqual((await dispatch(self.api,RateLimiter(),'GET','contacts','',{}))[0],401)
                user=SimpleNamespace(id=1,first_name='P1')
                message=SimpleNamespace(from_user=user,chat=SimpleNamespace(id=1),answer=AsyncMock())
                await B.cmd_contacts(message,SimpleNamespace(args='old'))
                self.assertIn('Наш личный разговор',message.answer.await_args.args[0])
                cb=self.callback('npc:write:old')
                await B.contacts_callback(cb)
                self.advance(3)
                message.text='Увидимся завтра'
                self.assertTrue(await B.handle_pending_user_input(message))
                self.assertNotIn(1,B.USER_INPUT_STATE)
                await B.contacts_callback(self.callback('npc:write:old'))
                self.assertIn(1,B.USER_INPUT_STATE)
                await B.contacts_callback(self.callback('npc:list:all'))
                self.assertNotIn(1,B.USER_INPUT_STATE)
                self.assertIn('Увидимся завтра',json.dumps(self.game.view(1),ensure_ascii=False))
        asyncio.run(run())

    def test_actual_local_save_reload_preserves_timers_and_ledger(self):
        async def run():
            self.act('maloy','hire')
            self.act('boroda','loan',amount=5000)
            self.act('sanya','help')
            self.advance(3600)
            with tempfile.TemporaryDirectory() as folder, patch.object(B,'MEMORY_FILE',str(Path(folder)/'memory.json')),patch.object(B,'UPSTASH_URL',''),patch.object(B,'UPSTASH_TOKEN',''),patch.object(B,'_LAST_SAVED_HASH',None),patch.object(B,'chat_history',{}):
                await B.save_memory_to_storage(reason='Контакты: проверка')
                saved=json.loads(Path(B.MEMORY_FILE).read_text())
                B.LONG_TERM_MEMORY=saved
                self.e=B.get_user_economy(1)
                balance=self.e['balance']
                self.game.settle_all()
                self.assertEqual(self.e['balance'],balance)
                self.assertEqual(self.e['maloy_contract']['paid'],1)
                self.assertEqual(self.game.contact(self.e,'sanya')['helped'],1)
                self.assertEqual(self.e['boroda_loan']['remaining'],5000)
                self.assertTrue(any('Контакты' in x['reason'] for x in self.e['ledger']))
                self.assertIsInstance(KumarWebApi(B).snapshot({'id':1})['maloy_active'],bool)
        asyncio.run(run())
