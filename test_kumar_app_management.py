import asyncio
import unittest
from unittest.mock import AsyncMock,patch
from test_kumar_gameplay import B
from kumar_webapp import KumarWebApi,ApiError
from kumar_economy import daily_reward,reserve_zamut,zamut_authority

class ManagementTests(unittest.TestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY={};B.ACTIVE_DUELS.clear();B.ACTIVE_ZAMUTS.clear()
        notifier=patch.object(B.bot,'send_message',new_callable=AsyncMock);notifier.start();self.addCleanup(notifier.stop)
        self.api=KumarWebApi(B)
        for uid in (1,2,3):B.get_user_economy(uid,str(uid))['balance']=100000
    def test_admin_access_and_commands(self):
        async def run():
            with self.assertRaises(ApiError):await self.api.get_admin({'id':1},{})
            with self.assertRaises(ApiError):await self.api.act_admin({'id':1},{'command':'setbal 2 0','is_admin':True})
            self.assertEqual(B.get_user_economy(2)['balance'],100000)
            with self.assertRaises(ApiError):await self.api.act_admin_panel({'id':1},{'data':'adm:main'})
            B.grant_admin(1)
            panel=await self.api.act_admin_panel({'id':1},{'data':'adm:main'})
            self.assertTrue(any(b['data']=='adm:give_prompt' for b in panel['buttons']))
            await self.api.act_admin_panel({'id':1},{'data':'adm:give_prompt'})
            await self.api.act_admin_panel({'id':1},{'input':True,'text':'2'})
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                await self.api.act_admin_panel({'id':1},{'input':True,'text':'10'})
            self.assertEqual(B.get_user_economy(2)['balance'],100010)
            B.get_user_economy(2)['balance']=100000
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                r=await self.api.act_admin({'id':1},{'command':'addbal 2 123'})
            self.assertEqual(B.get_user_economy(2)['balance'],100123)
            self.assertTrue(self.api.snapshot({'id':1})['is_admin'])
        asyncio.run(run())
    def test_pay_and_duel_conservation_permissions_replay(self):
        async def run():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                for amount in (-1,True,100001):
                    with self.assertRaises(ApiError):await self.api.act_pay({'id':1},{'target':2,'amount':amount})
                await self.api.act_pay({'id':1},{'target':2,'amount':100})
                self.assertEqual(B.get_user_economy(1)['balance'],99900)
                await self.api.act_duel({'id':1},{'target':2,'amount':100})
                key=next(iter(B.ACTIVE_DUELS))
                for uid in (1,3):
                    with self.assertRaises(ApiError):await self.api.act_duel({'id':uid},{'id':key,'action':'accept'})
                with patch('random.random',return_value=0):await self.api.act_duel({'id':2},{'id':key,'action':'accept'})
                self.assertEqual(sum(B.get_user_economy(u)['balance'] for u in (1,2)),200000)
                with self.assertRaises(ApiError):await self.api.act_duel({'id':2},{'id':key,'action':'accept'})
        asyncio.run(run())
    def test_business_owner_rights_hire_wages_upgrades(self):
        async def run():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                await self.api.act_buy({'id':1},{'item':'kebab_shop'})
                with self.assertRaises(ApiError):await self.api.act_business({'id':2},{'action':'buy_repair','owner':1})
                await self.api.act_business({'id':1},{'action':'hire','target':2})
                await self.api.act_business({'id':1},{'action':'wages','napas':300,'auth':20})
                with self.assertRaises(ApiError):await self.api.act_business({'id':1},{'action':'wages','napas':501,'auth':0})
                await self.api.act_business({'id':1},{'action':'buy_repair'})
                self.assertEqual(self.api.snapshot({'id':1})['kebab_shop']['napas'],850)
                balance=B.get_user_economy(1)['balance']
                await self.api.act_business({'id':1},{'action':'buy_repair'})
                self.assertEqual(B.get_user_economy(1)['balance'],balance)
                await self.api.act_business({'id':1},{'action':'fire'})
                self.assertIsNone(B.get_user_economy(1)['kebab_shop']['worker_id'])
        asyncio.run(run())
    def test_transport_and_items_percent_growth(self):
        self.assertGreater(daily_reward(1000000,.1),5000)
        for items,wait,auth in (([],3,25),(['bmw_e39'],2,40),(['boomer'],1,60)):
            e={'items':items}
            reserve_zamut(e,100)
            self.assertEqual(e['zamut_ready_ts'],100+wait)
            self.assertEqual(B.get_zamut_wait_seconds(items),wait)
            self.assertEqual(zamut_authority(items),auth)
            self.assertEqual(zamut_authority(items+['lucky_chain']),auth+5)
        self.assertEqual(B.get_zamut_win_chance(['sneakers']),77)
        async def run():
            with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):
                await self.api.act_buy({'id':1},{'item':'sneakers'})
                with self.assertRaises(ApiError):await self.api.act_buy({'id':1},{'item':'sneakers'})
        asyncio.run(run())
