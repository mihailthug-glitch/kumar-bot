"""Balance boundaries and parity between actual chat/API handlers."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from test_kumar_gameplay import B, signed
from kumar_webapp import KumarWebApi, ApiError, RateLimiter, dispatch
from kumar_economy import daily_reward, reserve_zamut, KEBAB_SHOP_PRICE, GREEN_MULTIPLIER

class EconomyTests(unittest.TestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY = {}
        B.ACTIVE_ZAMUTS.clear()
        B.POLICE_ENCOUNTERS.clear()
        self.e = B.get_user_economy(1, 'One')
        self.e['balance'] = 50000
        self.api = KumarWebApi(B)
        self.user = SimpleNamespace(id=1, first_name='One')
        self.callback = SimpleNamespace(from_user=self.user, data='', answer=AsyncMock(), message=SimpleNamespace(edit_text=AsyncMock()))

    def test_daily_boundaries_and_chat_api_parity(self):
        for balance in (0,1999,2000,5500,1000000):
            for fraction in (.04,.1): self.assertTrue(daily_reward(balance,fraction)>=2000)
        async def scenario():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock),patch.object(B,'update_chat_meta'),patch('random.uniform',return_value=.04):
                self.e['balance']=5500
                await self.api.act_free({'id':1},{})
                expected=self.e['balance']
                with self.assertRaises(ApiError): await self.api.act_free({'id':1},{})
                self.e.update(balance=5500,last_free_ts=0)
                await B.cmd_free(SimpleNamespace(from_user=self.user,reply=AsyncMock()))
                self.assertEqual(self.e['balance'],expected)
        asyncio.run(scenario())

    def test_casino_all_outcomes_chat_api_parity_and_return(self):
        async def scenario():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                for roll,landed in ((0,'red'),(.5,'black'),(.99,'green')):
                    for chosen in ('red','black','green'):
                        self.e['balance']=50000
                        with patch('random.random',return_value=roll): r=await self.api.act_casino({'id':1},{'bet':100,'color':chosen})
                        expected=self.e['balance']
                        self.e['balance']=50000;B.CASINO_BETS[1]=100
                        self.callback.data='casino:spin:'+chosen
                        with patch('random.random',return_value=roll): await B.casino_callback_handler(self.callback)
                        self.assertEqual(self.e['balance'],expected)
                        if chosen==landed=='green': self.assertEqual(expected,50000-100+100*GREEN_MULTIPLIER)
        asyncio.run(scenario())
        self.assertLess(.027*GREEN_MULTIPLIER,1)

    def test_shared_zamut_reservation_and_replay(self):
        async def scenario():
            self.e['zamut_ready_ts']=B.now_local().timestamp()+30
            with self.assertRaises(ApiError): await self.api.act_zamut({'id':1},{})
            self.callback.data='shop:zamut'
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock): await B.shop_callback_handler(self.callback)
            self.assertEqual(self.e['balance'],50000)
            self.e['zamut_ready_ts']=0
            self.assertFalse(reserve_zamut(self.e,100))
            self.assertTrue(reserve_zamut(self.e,102))
            self.assertFalse(reserve_zamut(self.e,103))
        asyncio.run(scenario())

    def test_shop_price_quest_and_net_income(self):
        async def scenario():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                self.e['quest']={'type':'spend','target':500,'progress':0,'completed':False,'reward_napas':0,'reward_auth':0}
                await self.api.act_buy({'id':1},{'item':'kebab_shop'})
                self.assertEqual(self.e['balance'],50000-KEBAB_SHOP_PRICE)
                self.assertTrue(self.e['quest']['completed'])
                self.e['kebab_shop'].update(worker_id=2,wage_napas=300,wage_auth=20)
                B.get_user_economy(2)
                self.assertEqual(self.api.snapshot({'id':1})['kebab_shop']['napas'],700)
                self.e['kebab_shop']=None;self.e['balance']=50000;self.e['quest']=None
                self.callback.data='shop:buy_kebab_shop'
                await B.shop_callback_handler(self.callback)
                self.assertEqual(self.e['balance'],50000-KEBAB_SHOP_PRICE)
        asyncio.run(scenario())

    def test_successful_zamut_payout_chat_api_parity(self):
        async def scenario():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock), patch.object(B,'get_zamut_wait_seconds',return_value=0), patch('random.random',return_value=.9),patch('kumar_contacts.RNG.random',return_value=.9),patch('random.randint',return_value=180):
                for items, gain in (([],25), (['bmw_e39'],40), (['boomer'],60), (['boomer','lucky_chain'],65)):
                    self.e.update(balance=50000,authority=40,zamut_ready_ts=0,items=items,quest=None)
                    result = await self.api.act_zamut({'id':1},{})
                    self.assertEqual((self.e['balance'],self.e['authority']),(50120,40+gain))
                    self.assertIn(f'+{gain} авторитета',result['msg'])
                    snapshot = self.api.snapshot({'id':1})
                    self.assertEqual(snapshot['zamut']['authority'],gain)
                    self.assertEqual(snapshot['title'],'Пацан с района')
                    self.e.update(balance=50000,authority=40,zamut_ready_ts=0,items=items,quest=None)
                    self.callback.data='shop:zamut'
                    await B.shop_callback_handler(self.callback)
                    self.assertEqual((self.e['balance'],self.e['authority']),(50120,40+gain))
        asyncio.run(scenario())

    def test_new_quest_rewards_and_existing_quest_preserved(self):
        for template in B.QUEST_TEMPLATES:
            with patch.object(B.random,'choice',return_value=template), patch.object(B.random,'randint',side_effect=lambda low,high:low):
                quest = B.generate_daily_quest(self.e)
            self.assertEqual(quest['reward_auth'],template['reward_auth'][0])
            self.assertGreaterEqual(quest['reward_auth'],30)
        old = {'type':'zamuts','target':1,'progress':0,'completed':False,'reward_napas':100,'reward_auth':20}
        self.e.update(quest=old,authority=40)
        self.assertIs(B.get_or_refresh_quest(self.e),old)
        B.add_quest_progress(self.e,'zamuts')
        self.assertEqual(self.e['authority'],60)
        self.assertEqual(B.get_title(self.e['authority']),'Пацан с района')
        B.add_quest_progress(self.e,'zamuts')
        self.assertEqual(self.e['authority'],60)

    def test_permanent_store_prices_chat_api_parity(self):
        actions={'bat':'buy_bat','bulik':'buy_bulik','flashlight':'buy_flashlight','glock':'buy_glock','bmw_e39':'buy_e39','boomer':'buy_boomer','house':'buy_house','sneakers':'extra_sneakers','lucky_chain':'extra_lucky_chain'}
        async def scenario():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                for item,action in actions.items():
                    self.e.update(balance=100000,items=[])
                    await self.api.act_buy({'id':1},{'item':item})
                    expected=self.e['balance']
                    self.e.update(balance=100000,items=[])
                    self.callback.data='shop:'+action
                    await B.shop_callback_handler(self.callback)
                    self.assertEqual(self.e['balance'],expected,item)
                    self.assertIn(item,self.e['items'])
        asyncio.run(scenario())

    def test_police_all_actions_chat_api_parity(self):
        async def scenario():
            self.e['items']=['glock']
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                for action in ('run','shoot','snitch'):
                    for roll in (0,.99):
                        self.e.update(balance=1000000,authority=100000)
                        B.POLICE_ENCOUNTERS['test']={'user_id':1}
                        with patch('random.random',return_value=roll): await self.api.act_police({'id':1},{'enc':'test','action':action})
                        expected=(self.e['balance'],self.e['authority'])
                        self.e.update(balance=1000000,authority=100000)
                        B.POLICE_ENCOUNTERS['test']={'user_id':1};self.callback.data='police:'+action+':test'
                        with patch('random.random',return_value=roll): await B.police_callback_handler(self.callback)
                        self.assertEqual((self.e['balance'],self.e['authority']),expected)
                        self.assertLessEqual(abs(self.e['balance']-1000000),50000)
        asyncio.run(scenario())
