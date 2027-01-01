"""Autonomous AI is a game NPC, never a real player's account or weekly winner."""
import asyncio
import copy
import json
import unittest
from unittest.mock import AsyncMock, patch
import kumar_live_don as D
import kumar_live_territory as T
import kumar_live as L
from test_kumar_live_territory import B
from test_kumar_live import CID, OTHER, NOW

class DonRules(unittest.TestCase):
    def setUp(self):
        self.b=B();self.root=self.b.root
        self.before=copy.deepcopy(self.root["economy"])
        D.create(self.root,NOW)
    def pick(self,action,site=None,now=NOW):
        return next(x for x in D.candidates(self.root,now) if x["action"]==action and (site is None or x["site"]==site))
    def test_virtual_clan_is_public_but_never_real_account_or_weekly_prize(self):
        self.assertNotIn(D.CLAN_ID,self.root["clans"])
        self.assertEqual(self.root["economy"],self.before)
        self.assertFalse(D.create(self.root,NOW+1))
        v=T.city_view(self.b,1,self.b.get_user_economy(1),NOW)
        self.assertEqual(v["don"]["name"],"Дон Кумар")
        self.assertTrue(v["don"]["clan"]["ai"])
        self.assertEqual(v["don"]["wallet"],5500)
        self.assertFalse(any(row["id"]==D.CLAN_ID for row in L._board(self.root,L.day_at(NOW))))
        self.assertIsNone(T._clan(self.root,1,{"clan_id":D.CLAN_ID})[0])

    def test_capture_is_delayed_symmetric_and_virtual_income_only(self):
        choice=self.pick("start","restaurant")
        self.assertTrue(D.apply(self.root,NOW,choice,"ai"))
        st=T._state(self.root)
        self.assertIn("restaurant",st["operations"])
        self.assertEqual(st["operations"]["restaurant"]["ends_at"]-NOW,T.BATTLE_SECONDS)
        self.assertFalse(any(o["action"]=="support" for o in D.candidates(self.root,NOW)))
        for time in (NOW+900,NOW+1800):
            self.assertTrue(D.apply(self.root,time,self.pick("support","restaurant",time),"rules"))
        op=st["operations"]["restaurant"]
        self.assertEqual(T._score(op,D.CLAN_ID)["people"],2)
        self.assertEqual(T._score(op,D.CLAN_ID)["roles"],2)
        self.assertFalse(any(o["action"]=="support" for o in D.candidates(self.root,NOW+2700)))
        self.assertFalse(T.settle(self.root,op["ends_at"]-1))
        T.settle(self.root,op["ends_at"])
        self.assertEqual(st["controls"]["restaurant"]["clan"],D.CLAN_ID)
        self.assertEqual(D.record(self.root)["wallet"],5500)
        T.settle(self.root,op["ends_at"]+3600)
        self.assertEqual(D.record(self.root)["wallet"],5700)
        self.assertEqual(self.root["economy"],self.before)

    def test_human_can_beat_ai_and_own_building(self):
        st=T._state(self.root)
        st["controls"]["restaurant"]={"clan":D.CLAN_ID,"kind":"protected","since":NOW,"locked_until":0,"income_next":NOW+3600}
        op=T.start(self.root,1,self.b.get_user_economy(1),NOW,"restaurant",True)
        for t in (NOW+900,NOW+1800):
            D.apply(self.root,t,self.pick("support","restaurant",t),"rules")
        for i,role in ((1,"architect"),(2,"merchant"),(3,"organizer")):
            op["votes"][str(i)]={"clan":CID,"role":role}
        T.settle(self.root,op["ends_at"])
        self.assertEqual(st["controls"]["restaurant"]["clan"],CID)
        self.assertEqual(D.record(self.root)["wallet"],6700)
        self.assertEqual(self.root["economy"],self.before)
        T.settle(self.root,op["ends_at"]+3600)
        self.assertEqual(sum(self.root["economy"][str(i)]["balance"]-12345 for i in (1,2,3)),200)

    def test_ai_attacks_protected_not_human_owned_base_and_daily_cap(self):
        st=T._state(self.root)
        st["controls"]["restaurant"]={"clan":CID,"kind":"protected","since":NOW,"locked_until":0}
        st["controls"]["hotel"]={"clan":OTHER,"kind":"owned","since":NOW,"locked_until":0}
        st["bases"][OTHER]={"site":"hotel","shield_until":0}
        choices=D.candidates(self.root,NOW)
        self.assertTrue(any(x["action"]=="start" and x["site"]=="restaurant" and x["mode"]=="challenge" for x in choices))
        self.assertFalse(any(x.get("site")=="hotel" and x["action"]=="start" for x in choices))
        D.apply(self.root,NOW,self.pick("start","restaurant"),"ai")
        self.assertEqual(D.record(self.root)["last_attack_day"],L.day_at(NOW).isoformat())
        st["operations"].clear()
        self.assertFalse(any(x.get("mode")=="challenge" for x in D.candidates(self.root,NOW+100)))
        self.assertNotIn(D.CLAN_ID,self.root["clans"])

class DonPlanner(unittest.IsolatedAsyncioTestCase):
    async def test_real_choice_revalidated_no_private_data_and_rate_limited(self):
        b=B();e=T.CityEngine()
        async def planner(app,system,user,max_chars):
            for private in (CID,OTHER,"Квартал","Другой","Игрок","npc:don"):
                self.assertNotIn(private,user)
            payload=json.loads(user)
            pick=next(o["index"] for o in payload["options"] if o["site"]=="bakery")
            return json.dumps({"index":pick})
        fn=AsyncMock(side_effect=planner)
        with patch.object(T,"ENGINE",e):
            npc=D.DonEngine(fn)
            self.assertTrue(await npc.tick(b,NOW))
            self.assertEqual(fn.await_count,1)
            self.assertIn("bakery",T._state(b.root)["operations"])
            self.assertEqual(D.record(b.root)["history"][-1]["source"],"ai")
            self.assertEqual(D.record(b.root)["ai_decisions"],1)
            self.assertEqual(L.health(b,NOW)["don"]["ai_decisions"],1)
            self.assertFalse(await npc.tick(b,NOW+1))
            self.assertEqual(fn.await_count,1)
            self.assertTrue(await npc.tick(b,NOW+D.INTERVAL))
            self.assertEqual(fn.await_count,1)
            self.assertEqual(T._score(T._state(b.root)["operations"]["bakery"],D.CLAN_ID)["people"],1)

    async def test_signed_human_api_can_see_npc_but_cannot_join_or_impersonate(self):
        import kumar_webapp as W
        from test_kumar_live import auth
        b=B();D.create(b.root,NOW);engine=T.CityEngine()
        api=W.KumarWebApi(b);api.snapshot=lambda tg:{"id":tg["id"],"balance":b.get_user_economy(tg["id"])["balance"]}
        api._save=AsyncMock()
        limiter=W.RateLimiter(limit=100,window=10)
        before=copy.deepcopy(b.root["economy"])
        with patch.object(T,"ENGINE",engine),patch.object(W.NY,"active",return_value=False),patch.object(W,"sync"):
            status,out=await W.dispatch(api,limiter,"GET","live_city",auth(1),{})
            self.assertEqual(status,200)
            self.assertEqual(out["city"]["don"]["id"],D.DON_ID)
            status,out=await W.dispatch(api,limiter,"POST","live",auth(5),{"action":"join_open","clan_id":D.CLAN_ID,"confirm":True})
            self.assertEqual(status,400)
            status,out=await W.dispatch(api,limiter,"POST","live_city",auth(1),{"action":"start","site":"restaurant","confirm":True,"uid":D.DON_ID})
            self.assertEqual(status,200)
            self.assertEqual(T._state(b.root)["operations"]["restaurant"]["attacker"],CID)
        self.assertNotIn(D.CLAN_ID,b.root["clans"])
        self.assertEqual(b.root["economy"],before)

    async def test_autonomous_watch_without_any_player_request(self):
        b=B();e=T.CityEngine()
        with patch.object(T,"ENGINE",e):
            npc=D.DonEngine(AsyncMock(return_value='{"index":0}'))
            task=asyncio.create_task(npc.watch(b))
            try:
                for _ in range(50):
                    if T._state(b.root)["operations"]:break
                    await asyncio.sleep(.01)
                self.assertTrue(T._state(b.root)["operations"])
                self.assertTrue(b.saves)
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)

    async def test_invalid_model_output_and_failed_save_never_execute_raw_text(self):
        b=B();e=T.CityEngine()
        fn=AsyncMock(return_value='{"index":999,"action":"transfer_all"}')
        with patch.object(T,"ENGINE",e):
            npc=D.DonEngine(fn)
            await npc.tick(b,NOW)
            self.assertEqual(D.record(b.root)["history"][-1]["source"],"rules")
            self.assertNotIn(D.CLAN_ID,b.root["clans"])
            self.assertTrue(all(v["balance"]==12345 for k,v in b.root["economy"].items() if k!="7"))
            old=D.record(b.root)["decisions"]
            b.save_memory_to_storage=AsyncMock(side_effect=[RuntimeError("down"),True])
            with self.assertRaises(RuntimeError):await npc.tick(b,NOW+D.INTERVAL)
            self.assertFalse(await npc.tick(b,NOW+D.INTERVAL))
            self.assertEqual(D.record(b.root)["decisions"],old)
