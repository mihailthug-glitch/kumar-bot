import asyncio
import copy
import hashlib
import hmac
import json
import time
import unittest
from datetime import datetime, date, timedelta
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

import kumar_live as L
import kumar_webapp as W


def ts(day, hour=12):
    return datetime.combine(day, datetime.min.time(), L.TZ).replace(hour=hour).timestamp()


DAY = date(2027, 1, 1)
NOW = ts(DAY)
CID = "cafebabe"
OTHER = "decafbad"


class FakeB:
    BOT_TOKEN = "qa-only-token"
    TITLE_THRESHOLDS = [(0,"Новичок")]
    def __init__(self):
        self.now = NOW
        self.root = {"clans": {CID: {"id": CID, "name": "Квартал", "emoji": "🏴", "owner_id": 1,
                                    "members": [1,2,3], "balance": 777, "level": 4,
                                    "roles": {"2": "deputy"}, "old_fields": {"keep": True}},
                              OTHER: {"id": OTHER, "name": "Другой", "owner_id": 4, "members":[4],
                                      "balance": 33}},
                     "economy": {str(i): {"clan_id": CID if i<4 else OTHER if i==4 else None, "balance": 12345,
                                          "authority": 7, "inventory": ["kept"]} for i in range(1,7)},
                     "evolution": {"buildings": {"bank": {"level": 2}, "school": {"level": 0}}}}
        self.saves = []
    def get_global_data(self): return self.root
    def get_user_economy(self, uid, name=""): return self.root["economy"][str(uid)]
    def now_local(self): return datetime.fromtimestamp(self.now,L.TZ)
    def resolve_user_display_name(self, uid, **kw): return "Игрок "+str(uid)
    def is_admin(self, uid): return uid == 1
    def get_clan(self, cid): return self.root["clans"].get(cid)
    def get_title(self, auth): return "Тест"
    def _daily_rank_data(self): return {"baseline": {str(i):0 for i in range(1,7)}}
    def accrue_kebab_shops(self): return False
    async def save_memory_to_storage(self, **kw): self.saves.append(copy.deepcopy(self.root)); return True
    def join_clan(self, uid, cid):
        econ=self.get_user_economy(uid)
        if econ.get("clan_id") or len(self.root["clans"][cid]["members"]) >= 15:
            return False, "Уже в бригаде или мест нет"
        self.root["clans"][cid]["members"].append(uid);econ["clan_id"]=cid
        return True,"ok"
    def create_clan(self, uid, name):
        e=self.get_user_economy(uid)
        if e.get("clan_id") or e["balance"]<500: return False,"Нельзя создать"
        e["balance"]-=500;e["clan_id"]="1234abcd";self.root["clans"]["1234abcd"]={"id":"1234abcd","name":name,"owner_id":uid,"members":[uid],"balance":0}
        return True,"1234abcd"


def body(b, uid, role="architect", track="build", day=DAY):
    return {"action": "contribute","day":day.isoformat(),"confirm":True,"role":role,
            "track":track,"clan_id":b.get_user_economy(uid)["clan_id"],"steps":L._contract(day,role)[1]}


class LiveRules(unittest.TestCase):
    def setUp(self): self.b=FakeB()
    def vote(self,uid,role="architect",track="build",day=DAY):
        return L.contribute(self.b,uid,self.b.get_user_economy(uid),ts(day),body(self.b,uid,role,track,day))
    def view(self,uid=1,day=DAY,token=None):
        return L.view(self.b,uid,self.b.get_user_economy(uid),ts(day),token)

    def test_old_fields_balance_and_city_untouched(self):
        before=copy.deepcopy(self.b.root)
        self.vote(1);self.vote(2,"merchant");self.vote(3,"organizer")
        self.assertEqual(self.view()["team"]["today"]["score"],3)
        self.assertEqual(self.view()["team"]["week_score"],3)
        self.assertEqual(self.view()["team"]["treasury"],777)
        after=copy.deepcopy(self.b.root)
        for e in after["economy"].values():e.pop("live_2027",None)
        after["clans"][CID].pop("live_2027")
        after.pop("live_metrics_2027",None)
        self.assertEqual(after,before)

    def test_role_diversity_not_count_or_money(self):
        self.vote(1)
        self.assertEqual(self.view()["team"]["today"]["score"],0)
        self.vote(2)
        self.assertEqual(self.view()["team"]["today"]["score"],0)
        self.vote(3,"merchant")
        self.assertEqual(self.view()["team"]["today"]["score"],2)
        self.assertEqual(self.view()["team"]["today"]["participants"],3)

    def test_same_day_idempotence_and_membership_change(self):
        self.vote(1)
        saved=copy.deepcopy(self.b.root)
        self.assertIn("уже",self.vote(1))
        self.assertEqual(self.b.root,saved)
        self.b.root["clans"][CID]["members"].remove(1)
        self.b.root["clans"][OTHER]["members"].append(1)
        self.b.get_user_economy(1)["clan_id"]=OTHER
        self.vote(1,"merchant","trade")
        self.assertNotIn("live_2027",self.b.root["clans"][OTHER])
        self.assertEqual(self.b.get_user_economy(1)["live_2027"]["days"],1)

    def test_stale_clan_unconfirmed_wrong_puzzle_and_malformed_rejected(self):
        base=body(self.b,1)
        before=copy.deepcopy(self.b.root)
        for patch_body in [{"clan_id":OTHER},{"confirm":False},{"day":"2027-01-02"},{"role":[]},{"track":{}},
                           {"steps":[]},{"steps":list(reversed(base["steps"]))},{"steps":base["steps"]+[base["steps"][0]]}]:
            with self.subTest(patch_body=patch_body),self.assertRaises(L.LiveError):
                L.contribute(self.b,1,self.b.get_user_economy(1),NOW,{**base,**patch_body})
            self.assertEqual(self.b.root,before)

    def test_majority_persists_and_forks_next_day(self):
        self.vote(1,"architect","trade");self.vote(2,"merchant","trade");self.vote(3,"organizer","community")
        tomorrow=DAY+timedelta(days=1)
        view=self.view(day=tomorrow)
        self.assertEqual(view["branch"],"trade")
        self.assertEqual(view["previous_choice"],"Новый рынок")
        self.assertEqual(view["team"]["tracks"],{"build":0,"trade":1,"community":0})
        self.assertTrue(view["chapter"]["choices"][1]["label"].startswith("Развить: "))
        self.assertFalse(view["personal"]["today"])
        self.vote(1,"architect","build",tomorrow)
        self.assertEqual(self.view(day=tomorrow)["personal"]["streak"],2)
        # Retain this week's participants until the prize is settled.
        past=self.b.root["clans"][CID]["live_2027"]["days"][DAY.isoformat()]
        self.assertIn("votes",past)
        monday=date(2027,1,4)
        L.settle_weekly(self.b,ts(monday))
        self.vote(1,"architect","build",monday)
        past=self.b.root["clans"][CID]["live_2027"]["days"][DAY.isoformat()]
        self.assertNotIn("votes",past)
        self.assertEqual(past["summary"]["score"],3)

    def _winning_teams(self):
        # 9 points, 6 points, 4 points; every eligible helper gets 2+ days.
        def add_team(cid, members):
            self.b.root["clans"][cid]={"id":cid,"name":cid,"owner_id":members[0],"members":members,"balance":0}
            for uid in members:
                self.b.root["economy"][str(uid)]={"clan_id":cid,"balance":100000,"authority":17,"limited_title":"🎄Легенда 2026"}
        add_team(CID,[1,2,3,7])
        add_team(OTHER,[4,5])
        add_team("1234abcd",[8,9])
        for offset in range(3):
            day=DAY+timedelta(days=offset)
            for uid,role in ((1,"architect"),(2,"merchant"),(3,"organizer"),(4,"architect"),(5,"merchant")):
                self.vote(uid,role,day=day)
            if offset<2:
                self.vote(8,"architect",day=day);self.vote(9,"merchant",day=day)
        self.vote(7,"architect",day=DAY)

    def test_weekly_prizes_exact_once_and_no_overwriting_title(self):
        self._winning_teams()
        monday=date(2027,1,4)
        self.assertTrue(L.settle_weekly(self.b,ts(monday)))
        expected={1:25000,2:25000,3:25000,4:15000,5:15000,8:10000,9:10000,7:0}
        for uid,amount in expected.items():
            e=self.b.get_user_economy(uid)
            self.assertEqual(e["balance"],100000+amount)
            self.assertEqual(e["authority"],17)
            self.assertEqual(e["limited_title"],"🎄Легенда 2026")
            self.assertEqual(bool(L.title_for(e)),amount>0)
        self.assertEqual(self.view(1,monday)["personal"]["prize"]["amount"],25000)
        self.assertEqual(self.view(1,monday)["personal"]["title"],"Дон недели")
        self.assertEqual(self.b.root["live_awards_2027"]["weeks"]["2026-12-28"]["recipients"],7)
        snapshot=copy.deepcopy(self.b.root)
        self.assertFalse(L.settle_weekly(self.b,ts(monday,23)))
        self.assertEqual(self.b.root,snapshot)

    def test_weekly_payout_stage_failure_is_atomic(self):
        self._winning_teams()
        before=copy.deepcopy(self.b.root)
        from kumar_tx import credit
        def fail_second(e,n,**kw):
            if n==15000:raise RuntimeError("staging failure")
            return credit(e,n,**kw)
        with patch("kumar_tx.credit",side_effect=fail_second),self.assertRaises(RuntimeError):
            L.settle_weekly(self.b,ts(date(2027,1,4)))
        self.assertEqual(self.b.root,before)

    def test_weekly_one_prize_even_if_player_switched_clans(self):
        self.vote(1);self.vote(2,"merchant")
        self.vote(1,day=DAY+timedelta(days=1));self.vote(2,"merchant",day=DAY+timedelta(days=1))
        self.b.root["clans"][CID]["members"].remove(1)
        self.b.root["clans"][OTHER]["members"].append(1)
        self.b.get_user_economy(1)["clan_id"]=OTHER
        self.vote(1,day=DAY+timedelta(days=2));self.vote(4,"merchant",day=DAY+timedelta(days=2))
        L.settle_weekly(self.b,ts(date(2027,1,4)))
        self.assertEqual(self.b.get_user_economy(1)["balance"],12345+25000)
        self.assertEqual(self.b.get_user_economy(4)["balance"],12345) # one successful day is not enough

    def test_weekly_prize_limit_and_balance_cap(self):
        from kumar_tx import MAX_BALANCE
        members=list(range(1,17))
        clan=self.b.root["clans"][CID]
        clan["members"]=members
        for uid in members:
            self.b.root["economy"][str(uid)]={"clan_id":CID,"balance":MAX_BALANCE-100,"authority":1}
        for offset in range(2):
            for i,uid in enumerate(members):
                self.vote(uid,("architect","merchant","organizer")[i%3],day=DAY+timedelta(days=offset))
        L.settle_weekly(self.b,ts(date(2027,1,4)))
        awards=[e.get("live_week_awards") for e in self.b.root["economy"].values() if e.get("live_week_awards")]
        self.assertEqual(len(awards),15)
        self.assertTrue(all(x["history"]["2026-12-28"]["amount"]==100 for x in awards))
        self.assertEqual(self.b.root["live_awards_2027"]["weeks"]["2026-12-28"]["paid"],1500)

    def test_weekly_best_reward_across_two_eligible_clans(self):
        first=date(2027,1,4)
        # Player 1 helps the first clan three days, then the second two days.
        for n in range(3):
            day=first+timedelta(days=n)
            self.vote(1,"architect",day=day);self.vote(2,"merchant",day=day)
        self.b.root["clans"][CID]["members"].remove(1)
        self.b.root["clans"][OTHER]["members"].append(1)
        self.b.get_user_economy(1)["clan_id"]=OTHER
        for n in (3,4):
            day=first+timedelta(days=n)
            self.vote(1,"architect",day=day);self.vote(4,"merchant",day=day)
        L.settle_weekly(self.b,ts(date(2027,1,11)))
        self.assertEqual(self.b.get_user_economy(1)["balance"],12345+25000)
        self.assertEqual(self.b.get_user_economy(4)["balance"],12345+15000)

    def test_tie_is_deterministic(self):
        self.vote(1,"merchant","community");self.vote(2,"architect","build")
        self.assertEqual(self.view(day=DAY+timedelta(days=1))["branch"],"build")

    def test_solo_can_complete_without_team_no_week_points(self):
        self.vote(5,"merchant","community")
        d=self.view(5)
        self.assertTrue(d["personal"]["today"])
        self.assertEqual(d["personal"]["days"],1)
        self.assertIsNone(d["team"])
        self.assertEqual(sum(r["week_score"] for r in d["map"]),0)

    def test_week_reset_champion_and_streak(self):
        self.vote(1,"architect");self.vote(2,"merchant")
        monday=date(2027,1,4)
        d=self.view(day=monday)
        self.assertEqual(d["team"]["week_score"],0)
        self.assertEqual(d["team"]["score"],2)
        self.assertTrue(d["team"]["last_week_champion"])
        self.assertEqual(d["last_week"][0]["id"],CID)
        self.assertEqual(d["personal"]["streak"],0)

    def test_retention_and_compaction_preserves_total(self):
        self.vote(1);self.vote(2,"merchant")
        later=DAY+timedelta(days=L.KEEP_DAYS+2)
        before=self.view(day=later)["team"]
        self.vote(1,"architect","trade",later)
        d=self.view(day=later)["team"]
        self.assertEqual(before["score"],d["score"])
        self.assertEqual(before["tracks"],d["tracks"])
        self.assertNotIn(DAY.isoformat(),self.b.root["clans"][CID]["live_2027"]["days"])

    def test_invitation_signed_expiring_and_requires_confirmation(self):
        token=L.make_invite(self.b.BOT_TOKEN,CID,DAY)
        self.assertLessEqual(len(token),64)
        self.assertEqual(L.verify_invite(self.b.BOT_TOKEN,token,DAY),CID)
        self.assertIsNone(L.verify_invite("wrong-secret",token,DAY))
        self.assertIsNone(L.verify_invite(self.b.BOT_TOKEN,token,DAY+timedelta(days=7)))
        self.assertIsNone(L.verify_invite(self.b.BOT_TOKEN,token.replace(CID,OTHER),DAY))
        read=self.view(5,token=token)
        self.assertEqual(read["invite"]["id"],CID)
        self.assertIsNone(self.b.get_user_economy(5)["clan_id"])
        with self.assertRaises(L.LiveError):
            L.join(self.b,5,self.b.get_user_economy(5),NOW,{"token":token,"confirm":False})
        L.join(self.b,5,self.b.get_user_economy(5),NOW,{"token":token,"confirm":True})
        self.assertEqual(self.b.get_user_economy(5)["clan_id"],CID)
        self.assertEqual(self.b.root["clans"][CID]["members"].count(5),1)
        with self.assertRaises(L.LiveError):
            L.join(self.b,4,self.b.get_user_economy(4),NOW,{"token":token,"confirm":True})

    def test_full_or_deleted_clan_fail_closed(self):
        token=L.make_invite(self.b.BOT_TOKEN,CID,DAY)
        self.b.root["clans"][CID]["members"]=list(range(1,16))
        self.assertIsNone(L.invite_target(self.b,token,NOW))
        self.b.root["clans"].pop(CID)
        self.assertIsNone(L.invite_target(self.b,token,NOW))

    def test_public_map_never_contains_member_ids_or_names(self):
        self.vote(1)
        d=self.view(5)
        self.assertIsNone(d["team"])
        blob=json.dumps(d["map"],ensure_ascii=False)
        self.assertNotIn("Игрок 1",blob)
        self.assertNotIn("votes",blob)
        self.assertNotIn("roster",blob)
        self.assertTrue(any(r["id"]==CID for r in d["map"]))
        owner=self.view(1)
        self.assertEqual(owner["team"]["roster"][0]["role"],"boss")
        self.assertTrue(owner["team"]["roster"][0]["participated"])

    def test_private_metrics_count_once_and_season_rollover(self):
        self.vote(1);self.vote(1);self.vote(2,"merchant")
        self.assertIsNone(self.view(2)["admin_stats"])
        self.assertEqual(self.view(1)["admin_stats"]["today"]["participants"],2)
        token=L.make_invite(self.b.BOT_TOKEN,CID,DAY)
        L.join(self.b,5,self.b.get_user_economy(5),NOW,{"token":token,"confirm":True})
        L.join(self.b,5,self.b.get_user_economy(5),NOW,{"token":token,"confirm":True})
        self.assertEqual(self.view(1)["admin_stats"]["today"]["invite_joins"],1)
        tomorrow=DAY+timedelta(days=1)
        self.vote(1,day=tomorrow)
        self.assertEqual(self.view(1,tomorrow)["admin_stats"]["today"]["returning"],1)
        later=DAY+timedelta(days=28)
        self.assertEqual(self.view(1,later)["chapter"]["season"],2)
        self.assertEqual(self.view(1,later)["chapter"]["number"],1)
        self.assertEqual(self.view(1,later)["team"]["score"],2)

    def test_clock_warsaw_dst_and_unique_contracts(self):
        spring=date(2027,3,28)
        start=ts(spring,hour=0)
        self.assertEqual(L.end_at(spring)-start,23*3600)
        fall=date(2027,10,31)
        self.assertEqual(L.end_at(fall)-ts(fall,hour=0),25*3600)
        self.assertEqual(len(L.EPISODES),28)
        for d in (DAY,DAY+timedelta(days=1)):
            for role,*_ in L.ROLES:
                contract,expected=L._contract(d,role)
                self.assertEqual(len({c["id"] for c in contract["cards"]}),4)
                self.assertEqual(len(expected),3)


class LiveDirector(unittest.IsolatedAsyncioTestCase):
    async def test_daily_single_flight_and_no_private_data(self):
        b=FakeB()
        async def planner(app,system,user,max_chars):
            self.assertNotIn("Квартал",user)
            self.assertNotIn(CID,user)
            self.assertNotIn("Игрок",user)
            self.assertEqual(json.loads(user)["restored_buildings"],1)
            await asyncio.sleep(.01)
            return json.dumps({"scene":"Кумар собирает жителей на площади. Ваша команда решит, какой новый проект появится в районе."},ensure_ascii=False)
        fn=AsyncMock(side_effect=planner)
        director=L.Director(fn)
        await asyncio.gather(*(director.ensure(b,NOW) for _ in range(8)))
        self.assertEqual(fn.await_count,1)
        self.assertEqual(len(b.saves),1)
        self.assertEqual(L.chapter(b.root,DAY)["source"],"ai")
        await L.Director(fn).ensure(b,NOW)  # process restart with persisted state
        self.assertEqual(fn.await_count,1)
        await director.ensure(b,ts(DAY+timedelta(days=1)))
        self.assertEqual(fn.await_count,2)

    async def test_weekly_persistence_retry_does_not_double_credit(self):
        b=FakeB()
        for d in (DAY,DAY+timedelta(days=1)):
            for uid, role in [(1,"architect"),(2,"merchant")]:
                L.contribute(b,uid,b.get_user_economy(uid),ts(d),body(b,uid,role,day=d))
        now=ts(date(2027,1,4))
        worker=L.WeeklySettler()
        save=AsyncMock(side_effect=[RuntimeError("db down"),True])
        b.save_memory_to_storage=save
        with self.assertRaises(RuntimeError):
            await worker.ensure(b,now)
        await asyncio.gather(worker.ensure(b,now),worker.ensure(b,now))
        self.assertEqual(save.await_count,2)
        self.assertEqual(b.get_user_economy(1)["balance"],12345+25000)
        self.assertFalse(worker.dirty)

    async def test_director_persist_retry_and_public_health(self):
        b=FakeB()
        planner=AsyncMock(return_value="fallback")
        d=L.Director(planner)
        save=AsyncMock(side_effect=[RuntimeError("db down"),True])
        b.save_memory_to_storage=save
        with self.assertRaises(RuntimeError):
            await d.ensure(b,NOW)
        await d.ensure(b,NOW)
        self.assertEqual(planner.await_count,1)
        self.assertEqual(save.await_count,2)
        health=L.health(b,NOW,territory=False)
        self.assertEqual(health["chapter"],{"day":DAY.isoformat(),"source":"script"})
        self.assertNotIn(CID,json.dumps(health))
        self.assertNotIn("economy",health)

    async def test_failed_or_invalid_provider_is_stable(self):
        for result in ('{"scene":"https://bad.example"}',"not json",RuntimeError("provider down")):
            b=FakeB()
            fn=AsyncMock(side_effect=result if isinstance(result,Exception) else None,return_value=result)
            director=L.Director(fn)
            await director.ensure(b,NOW)
            await director.ensure(b,NOW)
            self.assertEqual(fn.await_count,1)
            self.assertEqual(L.chapter(b.root,DAY)["source"],"script")


def auth(uid):
    fields={"auth_date":str(int(time.time())),"user":json.dumps({"id":uid,"first_name":"Test"},separators=(",",":"))}
    key=hmac.digest(b"WebAppData",FakeB.BOT_TOKEN.encode(),"sha256")
    check="\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    fields["hash"]=hmac.new(key,check.encode(),hashlib.sha256).hexdigest()
    return "tma "+urlencode(fields)


class LiveAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b=FakeB()
        self.api=W.KumarWebApi(self.b)
        self.api.live_director=L.Director(AsyncMock(return_value="fallback"))
        self.api.snapshot=lambda tg:{"id":tg["id"],"balance":self.b.get_user_economy(tg["id"])["balance"]}
        self.api._save=AsyncMock()
        self.limiter=W.RateLimiter(limit=100,window=10)
    async def req(self, method, data, header):
        with patch.object(W.NY,"active",return_value=False),patch.object(W,"sync"):
            return await W.dispatch(self.api,self.limiter,method,"live",header,data)
    async def test_brand_only_boss_can_set_and_public_directory_gets_it(self):
        body={"action":"brand","confirm":True,"emblem":"dragon","description":"Дружная команда"}
        status,_=await self.req("POST",body,auth(2))
        self.assertEqual(status,400)
        status,result=await self.req("POST",body,auth(1))
        self.assertEqual(status,200)
        self.assertEqual(result["live"]["team"]["badge"]["id"],"dragon")
        self.assertEqual(result["live"]["team"]["description"],"Дружная команда")
        self.assertEqual(result["live"]["team"]["roster"][1]["clan_badge"]["id"],"dragon")
        self.assertEqual(self.b.get_user_economy(1)["balance"],12345)
        status,result=await self.req("POST",{"_view":True},auth(5))
        self.assertEqual(status,200)
        row=next(x for x in result["live"]["directory"] if x["id"]==CID)
        self.assertEqual(row["badge"]["id"],"dragon")
        self.assertNotIn("roster",row)

    async def test_real_dispatch_signed_user_and_legacy_vote_rejected(self):
        status,_=await self.req("POST",body(self.b,1),"tma invalid")
        self.assertEqual(status,401)
        status,result=await self.req("POST",{"_view":True},auth(1))
        self.assertEqual(status,200)
        self.assertIn("chapter",result["live"])
        status,result=await self.req("POST",{**body(self.b,1),"uid":2},auth(1))
        self.assertEqual(status,400)
        self.assertIn("Обнови мини-апп",result["msg"])
        self.assertNotIn("live_2027",self.b.get_user_economy(1))
        self.assertNotIn("live_2027",self.b.get_user_economy(2))
    async def test_create_once_with_confirmation_and_existing_data(self):
        status,_=await self.req("POST",{"action":"create","name":"Новая бригада"},auth(5))
        self.assertEqual(status,400)
        status,r=await self.req("POST",{"action":"create","name":"Новая бригада","confirm":True},auth(5))
        self.assertEqual(status,200)
        self.assertEqual(r["live"]["team"]["name"],"Новая бригада")
        self.assertEqual(self.b.get_user_economy(5)["balance"],11845)
        status,_=await self.req("POST",{"action":"create","name":"Другая","confirm":True},auth(5))
        self.assertEqual(status,400)
        self.assertEqual(self.b.get_user_economy(5)["balance"],11845)
    async def test_search_and_open_join_confirmed_only(self):
        status,r=await self.req("POST",{"_view":True,"search":"кварт"},auth(5))
        self.assertEqual(status,200)
        self.assertEqual([x["id"] for x in r["live"]["candidates"]],[CID])
        status,_=await self.req("POST",{"action":"join_open","clan_id":CID},auth(5))
        self.assertEqual(status,400)
        self.assertIsNone(self.b.get_user_economy(5)["clan_id"])
        status,r=await self.req("POST",{"action":"join_open","clan_id":CID,"confirm":True},auth(5))
        self.assertEqual(status,200)
        self.assertEqual(r["live"]["team"]["id"],CID)

    async def test_api_invite_view_does_not_join_then_joins_authenticated_user(self):
        tok=L.make_invite(self.b.BOT_TOKEN,CID,DAY)
        status,r=await self.req("POST",{"_view":True,"token":tok},auth(5))
        self.assertEqual(status,200)
        self.assertEqual(r["live"]["invite"]["id"],CID)
        self.assertIsNone(self.b.get_user_economy(5)["clan_id"])
        status,r=await self.req("POST",{"action":"join","confirm":True,"token":tok,"uid":6},auth(5))
        self.assertEqual(status,200)
        self.assertEqual(r["live"]["team"]["id"],CID)
        self.assertIsNone(self.b.get_user_economy(6)["clan_id"])


if __name__=="__main__":
    unittest.main()
