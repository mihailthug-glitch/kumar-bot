"""Territory game: real rules, fake players, no real Telegram or currency changes."""
import asyncio
import copy
import math
import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import kumar_live as L
import kumar_live_territory as T
import kumar_webapp as W
from test_kumar_live import FakeB, CID, OTHER, NOW, DAY, auth, ts


class B(FakeB):
    def __init__(self):
        super().__init__()
        self.root["clans"][OTHER]["members"]=[4,5,6]
        for i in (4,5,6):self.root["economy"][str(i)]["clan_id"]=OTHER
        self.root["clans"][OTHER]["roles"]={"5":"deputy"}
        self.root["evolution"]["buildings"]["restaurant"]={"level":5,"owner_id":"9","investors":{"1":10000}}
        self.root["economy"]["7"]={"clan_id":None,"balance":5000,"authority":1}
    def add_clan(self,cid,owner,members):
        self.root["clans"][cid]={"id":cid,"name":cid,"owner_id":owner,"members":members,"balance":0}
        for u in members:self.root["economy"][str(u)]={"clan_id":cid,"balance":5000,"authority":1}


class TerritoryRules(unittest.TestCase):
    def setUp(self):self.b=B();self.root=self.b.root
    def open(self,uid=1,site="restaurant",now=NOW,confirm=True):
        return T.start(self.root,uid,self.b.get_user_economy(uid),now,site,confirm)
    def votes(self,op,ids,roles=("architect","merchant","organizer")):
        for i,uid in enumerate(ids):
            op["votes"][str(uid)]={"clan":self.b.get_user_economy(uid)["clan_id"],"role":roles[i%len(roles)]}
    def state(self):return self.root[T.STATE_KEY]
    def claim(self,site="restaurant",now=NOW):
        op=self.open(site=site,now=now);self.votes(op,[1,2])
        T.settle(self.root,op["ends_at"])
        return op["ends_at"]
    def own(self,site="restaurant",now=NOW):
        end=self.claim(site,now);op=self.open(site=site,now=end+T.PEACE_SECONDS)
        self.votes(op,[1,2]);T.settle(self.root,op["ends_at"])
        return op["ends_at"]
    def test_six_hours_and_municipal_spaces_neutral(self):
        self.assertEqual(T.BATTLE_SECONDS,21600)
        for site in ("hospital","school","police","bank","mayor","bridge"):
            with self.assertRaises(T.CityError):self.open(site=site)
        op=self.open()
        self.assertEqual(op["ends_at"]-NOW,21600)
        self.assertEqual(op["mode"],"protect")
    def test_officer_confirmation_membership_required(self):
        for uid,conf in [(3,True),(7,True),(1,False)]:
            with self.subTest(uid=uid),self.assertRaises(T.CityError):self.open(uid=uid,confirm=conf)
        self.root["clans"][CID]["roles"]["2"]="officer"
        op=self.open(uid=2)
        self.assertEqual(op["attacker"],CID)
    def test_control_requires_two_distinct_roles(self):
        op=self.open();self.votes(op,[1,2],roles=("architect",))
        self.assertFalse(T.settle(self.root,op["ends_at"]-1))
        self.assertTrue(T.settle(self.root,op["ends_at"]))
        self.assertNotIn("restaurant",self.state()["controls"])
        self.assertEqual(self.state()["history"][-1]["outcome"],"failed")
    def test_protect_own_base_does_not_change_legacy_assets_or_money(self):
        before=copy.deepcopy(self.root["evolution"])
        econ=copy.deepcopy(self.root["economy"])
        end=self.own()
        ctl=self.state()["controls"]["restaurant"]
        self.assertEqual(ctl["kind"],"owned")
        self.assertTrue(T.set_base(self.root,1,self.b.get_user_economy(1),end,"restaurant",True))
        self.assertEqual(self.state()["bases"][CID]["site"],"restaurant")
        self.assertEqual(self.root["evolution"],before)
        self.assertEqual(sum(self.root["economy"][str(i)]["balance"]-econ[str(i)]["balance"] for i in (1,2,3)),8*T.hourly_income("restaurant"))
        for i in (4,5,6,7):self.assertEqual(self.root["economy"][str(i)],econ[str(i)])
        self.assertFalse(T.set_base(self.root,1,self.b.get_user_economy(1),end,"restaurant",True))
    def test_hourly_income_exact_division_offline_and_no_duplicate(self):
        end=self.claim()
        original=[self.root["economy"][str(i)]["balance"] for i in (1,2,3)]
        self.assertFalse(T.settle(self.root,end+3599))
        self.assertTrue(T.settle(self.root,end+3600))
        got=[self.root["economy"][str(i)]["balance"]-original[i-1] for i in (1,2,3)]
        self.assertEqual(sum(got),200)
        self.assertLessEqual(max(got)-min(got),1)
        self.assertFalse(T.settle(self.root,end+3600))
        T.settle(self.root,end+10800)
        self.assertEqual([self.root["economy"][str(i)]["balance"]-original[i-1] for i in (1,2,3)],[200]*3)
        self.assertEqual(self.root["economy"]["4"]["balance"],12345)

    def test_migration_no_retroactive_income_and_departed_member_excluded(self):
        st=T._state(self.root)
        st["controls"]["bakery"]={"clan":CID,"kind":"protected","since":NOW-100000,"locked_until":0}
        T.settle(self.root,NOW)
        self.assertEqual(self.root["economy"]["1"]["balance"],12345)
        self.root["clans"][CID]["members"].remove(3)
        self.root["economy"]["3"]["clan_id"]=None
        T.settle(self.root,NOW+3600)
        self.assertEqual([self.root["economy"][str(i)]["balance"] for i in (1,2,3)],[12395,12395,12345])
        self.assertEqual(T.hourly_income("stadium"),1000)
        self.assertEqual(T.hourly_income("bank"),0)

    def test_capture_income_stops_at_deadline_and_new_controller_waits(self):
        end=self.claim();start=end+T.PEACE_SECONDS
        op=self.open(4,now=start);self.votes(op,[4,5])
        T.settle(self.root,op["ends_at"]+7200)
        self.assertEqual(sum(self.root["economy"][str(i)]["balance"]-12345 for i in (1,2,3)),8*200)
        self.assertEqual(self.root["economy"]["4"]["balance"],12345)
        T.settle(self.root,op["ends_at"]+10800)
        self.assertEqual(sum(self.root["economy"][str(i)]["balance"]-12345 for i in (4,5,6)),200)
        self.assertEqual(sum(self.root["economy"][str(i)]["balance"]-12345 for i in (1,2,3)),8*200)

    def test_tied_battle_defender_keeps_site(self):
        end=self.claim()
        op=self.open(4,now=end+T.PEACE_SECONDS)
        self.assertEqual(op["mode"],"challenge")
        self.votes(op,[4,5]);self.votes(op,[1,2])
        T.settle(self.root,op["ends_at"])
        self.assertEqual(self.state()["controls"]["restaurant"]["clan"],CID)
        self.assertEqual(self.state()["history"][-1]["outcome"],"defended")
        snapshot=copy.deepcopy(self.root)
        self.assertFalse(T.settle(self.root,op["ends_at"]+1))
        self.assertEqual(snapshot,self.root)
    def test_attack_win_transfers_protected_and_closes_base(self):
        end=self.own()
        T.set_base(self.root,1,self.b.get_user_economy(1),end,"restaurant",True)
        with self.assertRaises(T.CityError):self.open(4,now=end+T.PEACE_SECONDS)
        op=self.open(4,now=end+T.BASE_SHIELD_SECONDS)
        self.votes(op,[4,5,6]);self.votes(op,[1,2])
        T.settle(self.root,op["ends_at"])
        self.assertEqual(self.state()["controls"]["restaurant"]["clan"],OTHER)
        self.assertEqual(self.state()["controls"]["restaurant"]["kind"],"protected")
        self.assertNotIn(CID,self.state()["bases"])
    def test_capacity_checked_again_at_settle(self):
        st=T._state(self.root)
        for site in ("bakery","hotel"):
            st["controls"][site]={"clan":CID,"kind":"protected","since":0,"locked_until":0}
        op1=self.open(site="restaurant")
        op2=self.open(site="factory")
        self.votes(op1,[1,2]);self.votes(op2,[1,2])
        T.settle(self.root,op1["ends_at"])
        self.assertEqual(T._counts(st,CID)[0],3)
        self.assertEqual(sum(r["outcome"]=="capacity" for r in st["history"]),1)
    def test_start_cap_and_unique_operation(self):
        self.open(site="restaurant");self.open(site="bakery")
        with self.assertRaises(T.CityError):self.open(site="hotel")
        with self.assertRaises(T.CityError):self.open(uid=4,site="restaurant")
    def test_dissolved_clan_does_not_occupy_forever(self):
        self.claim()
        self.root["clans"].pop(CID)
        self.assertTrue(T.settle(self.root,NOW+T.BATTLE_SECONDS+1))
        self.assertNotIn("restaurant",self.state()["controls"])
    def test_release_and_base_assignment_membership(self):
        end=self.own()
        with self.assertRaises(T.CityError):T.set_base(self.root,3,self.b.get_user_economy(3),end,"restaurant",True)
        T.set_base(self.root,1,self.b.get_user_economy(1),end,"restaurant",True)
        with self.assertRaises(T.CityError):T.release(self.root,4,self.b.get_user_economy(4),"restaurant",True)
        with self.assertRaises(T.CityError):T.release(self.root,1,self.b.get_user_economy(1),"restaurant",False)
        T.release(self.root,1,self.b.get_user_economy(1),"restaurant",True)
        self.assertNotIn("restaurant",self.state()["controls"])
        self.assertNotIn(CID,self.state()["bases"])
    def test_public_map_contains_control_and_no_private_votes_or_balances(self):
        op=self.open();self.votes(op,[1,2])
        d=T.city_view(self.b,4,self.b.get_user_economy(4),NOW)
        b=next(b for b in d["buildings"] if b["id"]=="restaurant")
        self.assertFalse(b["operation"]["can_support"])
        self.assertNotIn("votes",b["operation"])
        self.assertNotIn("balance",b["operation"]["attacker"])
        self.assertEqual(b["operation"]["attack"]["roles"],2)
        self.assertEqual(len(d["buildings"]),24)
        self.assertEqual(d["city_level"],4)
        self.assertFalse(next(b for b in d["buildings"] if b["id"]=="hospital")["claimable"])


class TerritoryEngine(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b=B();self.e=T.CityEngine();self.now=NOW
    async def call(self,uid,action,**kw):
        return await self.e.act(self.b,uid,self.b.get_user_economy(uid),self.now,{"action":action,**kw})
    async def puzzle(self,uid,role="architect",kind="battle",site="restaurant"):
        q=(await self.call(uid,"challenge",site=site,role=role,kind=kind))["challenge"]
        self.now+=2
        return q,await self.call(uid,"submit",token=q["token"],sequence=list(reversed(q["sequence"])) if q["rule"]=="reverse" else q["sequence"])
    async def test_three_distinct_role_puzzles(self):
        for role,rule,count in (("architect","repeat",3),("merchant","route",4),("organizer","reverse",3)):
            q=(await self.call(7,"challenge",site="park",kind="patrol",role=role))["challenge"]
            self.assertEqual(q["rule"],rule)
            self.assertEqual(len(set(q["sequence"])),count)
            if role=="merchant":
                for a,b in zip(q["sequence"],q["sequence"][1:]):
                    self.assertEqual(abs(a%3-b%3)+abs(a//3-b//3),1)
        self.now+=2
        q=self.e.challenges[7]
        wrong=await self.call(7,"submit",token=q["token"],sequence=q["sequence"])
        self.assertFalse(wrong["valid"])
        result=await self.call(7,"submit",token=q["token"],sequence=list(reversed(q["sequence"])))
        self.assertTrue(result["valid"])

    async def test_puzzle_wrong_and_one_player_one_vote(self):
        await self.call(1,"start",site="restaurant",confirm=True)
        q=(await self.call(1,"challenge",kind="battle",site="restaurant",role="architect"))["challenge"]
        self.now+=2
        res=await self.call(1,"submit",token=q["token"],sequence=list(reversed(q["sequence"])))
        self.assertFalse(res["valid"])
        self.assertNotIn("live_2027",self.b.get_user_economy(1))
        with self.assertRaises(T.CityError):await self.call(2,"submit",token=q["token"],sequence=q["sequence"])
        res=await self.call(1,"submit",token=q["token"],sequence=q["sequence"])
        self.assertTrue(res["valid"])
        self.assertTrue(res["daily_counted"])
        with self.assertRaises(T.CityError):await self.call(1,"submit",token=q["token"],sequence=q["sequence"])
        with self.assertRaises(T.CityError):await self.call(1,"challenge",kind="battle",site="restaurant",role="merchant")
        self.assertEqual(self.b.get_user_economy(1)["balance"],12345)
    async def test_patrol_can_be_solo_and_counts_once(self):
        q,res=await self.puzzle(7,kind="patrol",site="park")
        self.assertTrue(res["valid"])
        self.assertTrue(res["daily_counted"])
        self.assertEqual(self.b.get_user_economy(7)["balance"],5000)
        with self.assertRaises(T.CityError):await self.call(7,"challenge",kind="patrol",site="park",role="architect")
    async def test_battle_participation_after_daily_patrol_no_duplicate_daily(self):
        await self.puzzle(1,kind="patrol",site="park")
        await self.call(1,"start",site="restaurant",confirm=True)
        q,res=await self.puzzle(1,role="merchant")
        self.assertFalse(res["daily_counted"])
        self.assertEqual(self.b.get_user_economy(1)["live_2027"]["days"],1)
        q,res=await self.puzzle(2,role="merchant")
        self.assertTrue(res["daily_counted"])
        op=self.b.root[T.STATE_KEY]["operations"]["restaurant"]
        self.now=op["ends_at"]
        result=await self.e.view(self.b,1,self.b.get_user_economy(1),self.now)
        # Both selected same role inside battle => no claim despite daily score.
        row=next(b for b in result["city"]["buildings"] if b["id"]=="restaurant")
        self.assertIsNone(row["control"])
    async def test_wrong_role_expiry_and_stale_membership(self):
        await self.call(1,"start",site="restaurant",confirm=True)
        with self.assertRaises(T.CityError):await self.call(1,"challenge",role="fake",kind="battle",site="restaurant")
        with self.assertRaises(T.CityError):await self.call(4,"challenge",role="architect",kind="battle",site="restaurant")
        q=(await self.call(1,"challenge",role="architect",kind="battle",site="restaurant"))["challenge"]
        self.now+=T.CHALLENGE_TTL+1
        with self.assertRaises(T.CityError):await self.call(1,"submit",token=q["token"],sequence=q["sequence"])
        q=(await self.call(1,"challenge",role="architect",kind="battle",site="restaurant"))["challenge"]
        self.now+=2;self.b.root["clans"][CID]["members"].remove(1);self.b.get_user_economy(1)["clan_id"]=OTHER
        with self.assertRaises(T.CityError):await self.call(1,"submit",token=q["token"],sequence=q["sequence"])
    async def test_base_access_presence_and_lost_control(self):
        st=T._state(self.b.root)
        st["controls"]["restaurant"]={"clan":CID,"kind":"owned","since":NOW,"locked_until":0}
        await self.call(1,"set_base",site="restaurant",confirm=True)
        first=await self.call(1,"enter_base")
        self.assertEqual(first["base"]["site"],"restaurant")
        second=await self.call(2,"enter_base")
        self.assertEqual(len(second["base"]["actors"]),2)
        saves=len(self.b.saves)
        self.now+=5
        moved=await self.call(1,"base_sync",x=200,y=-20)
        self.assertEqual(moved["base"]["position"],{"x":91.0,"y":12.0})
        self.assertEqual(len(self.b.saves),saves)
        with self.assertRaises(T.CityError):await self.call(4,"enter_base")
        with self.assertRaises(T.CityError):await self.call(1,"base_sync",x=math.inf,y=50)
        st["controls"]["restaurant"]={"clan":OTHER,"kind":"protected","since":self.now,"locked_until":0}
        with self.assertRaises(T.CityError):await self.call(1,"base_sync",x=50,y=50)
        self.assertNotIn(CID,st["bases"])
    async def test_hourly_credit_fenced_retry_and_restart_exact_once(self):
        st=T._state(self.b.root)
        st["controls"]["bakery"]={"clan":CID,"kind":"protected","since":NOW,"locked_until":0,"income_next":NOW+3600,"income_ticks":0}
        self.now=NOW+3600
        self.b.save_memory_to_storage=AsyncMock(side_effect=[RuntimeError("down"),True])
        with self.assertRaises(RuntimeError):await self.e.view(self.b,1,self.b.get_user_economy(1),self.now)
        await self.e.view(self.b,1,self.b.get_user_economy(1),self.now)
        self.assertEqual(self.b.save_memory_to_storage.await_count,2)
        self.assertEqual(sum(self.b.get_user_economy(i)["balance"]-12345 for i in (1,2,3)),100)
        fresh=T.CityEngine()
        await fresh.view(self.b,1,self.b.get_user_economy(1),self.now)
        self.assertEqual(self.b.save_memory_to_storage.await_count,2)
        self.assertEqual(sum(self.b.get_user_economy(i)["balance"]-12345 for i in (1,2,3)),100)

    async def test_failed_save_retries_without_duplicate_operation_or_weekly_vote(self):
        await self.call(1,"start",site="restaurant",confirm=True)
        q=(await self.call(1,"challenge",role="architect",kind="battle",site="restaurant"))["challenge"]
        self.now+=2
        save=AsyncMock(side_effect=[RuntimeError("down"),True]);self.b.save_memory_to_storage=save
        with self.assertRaises(RuntimeError):await self.call(1,"submit",token=q["token"],sequence=q["sequence"])
        await self.e.view(self.b,1,self.b.get_user_economy(1),self.now)
        self.assertEqual(save.await_count,2)
        self.assertEqual(len(self.b.root[T.STATE_KEY]["operations"]["restaurant"]["votes"]),1)
        self.assertEqual(self.b.get_user_economy(1)["live_2027"]["days"],1)
    async def test_request_queued_past_operation_deadline_rejected(self):
        await self.call(1,"start",site="restaurant",confirm=True)
        q=(await self.call(1,"challenge",site="restaurant",role="architect",kind="battle"))["challenge"]
        self.now+=2
        # The request carries an earlier timestamp but actually enters the engine after deadline.
        self.b.now=self.b.root[T.STATE_KEY]["operations"]["restaurant"]["ends_at"]
        with self.assertRaises(T.CityError):
            await self.call(1,"submit",token=q["token"],sequence=q["sequence"])
        self.assertNotIn("restaurant",self.b.root[T.STATE_KEY]["operations"])
        self.assertNotIn("live_2027",self.b.get_user_economy(1))

    async def test_watcher_finishes_due_operation_without_any_player_request(self):
        await self.call(1,"start",site="restaurant",confirm=True)
        await self.puzzle(1);await self.puzzle(2,role="merchant")
        op=self.b.root[T.STATE_KEY]["operations"]["restaurant"]
        self.b.now=op["ends_at"]
        running=asyncio.create_task(self.e.watch(self.b))
        try:
            for _ in range(50):
                if "restaurant" in self.b.root[T.STATE_KEY]["controls"]:break
                await asyncio.sleep(.01)
            self.assertEqual(self.b.root[T.STATE_KEY]["controls"]["restaurant"]["clan"],CID)
            self.assertTrue(self.b.saves[-1][T.STATE_KEY]["history"][-1]["winner"]==CID)
        finally:
            running.cancel()
            await asyncio.gather(running,return_exceptions=True)

    async def test_territory_director_separate_cache_aggregate_only(self):
        import json
        self.b.root["live_director_2027"]={DAY.isoformat():{"scene":"old","source":"script"}}
        await self.call(1,"start",site="restaurant",confirm=True)
        async def planner(app,system,user,max_chars):
            summary=json.loads(user)
            for x in ("Квартал","Другой",CID,OTHER,"Игрок"):
                self.assertNotIn(x,user)
            self.assertEqual(summary["active_operations"],1)
            return json.dumps({"scene":"Кумар созывает бригады на общую карту. Командам предстоит подтвердить своё влияние в районе."},ensure_ascii=False)
        fn=AsyncMock(side_effect=planner)
        director=L.Director(fn,territory=True)
        await asyncio.gather(*(director.ensure(self.b,NOW) for _ in range(3)))
        self.assertEqual(fn.await_count,1)
        self.assertEqual(T.briefing(self.b.root,DAY)["source"],"ai")
        self.assertEqual(self.b.root["live_director_2027"][DAY.isoformat()]["scene"],"old")
        self.assertEqual(L.health(self.b,NOW)["chapter"]["source"],"ai")
        self.assertEqual(L.health(self.b,NOW)["territory"],"territory-2027.2")

    async def test_api_authenticated_dispatch_and_ephemeral_base_no_generic_save(self):
        # Actual route /api/live_city dispatch with signed initData.
        api=W.KumarWebApi(self.b);api._save=AsyncMock()
        limiter=W.RateLimiter(limit=1000,window=10)
        with patch.object(W.NY,"active",return_value=False),patch.object(T,"ENGINE",self.e),patch.object(L.WEEKLY,"ensure",new=AsyncMock()):
            status,_=await W.dispatch(api,limiter,"GET","live_city","tma forged",{})
            self.assertEqual(status,401)
            status,r=await W.dispatch(api,limiter,"POST","live_city",auth(1),{"_view":True})
            self.assertEqual(status,200)
            self.assertIn("buildings",r["city"])
            status,r=await W.dispatch(api,limiter,"POST","live_city",auth(1),{"action":"start","site":"restaurant","confirm":True,"uid":4})
            self.assertEqual(status,200)
            self.assertEqual(self.b.root[T.STATE_KEY]["operations"]["restaurant"]["attacker"],CID)
            self.assertEqual(api._save.await_count,0)

if __name__=="__main__":unittest.main()
