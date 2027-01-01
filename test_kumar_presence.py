"""Authenticated Mini App presence and shared leaderboard privacy."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from test_kumar_live import FakeB, auth
import kumar_identity as I
import kumar_webapp as W


class PresenceRules(unittest.TestCase):
    def test_bucket_and_no_guess_from_telegram(self):
        e={"last_active_ts":1234567890}
        self.assertEqual(I.miniapp_presence(e),0)
        self.assertTrue(I.record_miniapp_presence(e,600.9))
        self.assertEqual(e["miniapp_seen_ts"],600)
        self.assertFalse(I.record_miniapp_presence(e,895))
        self.assertTrue(I.record_miniapp_presence(e,901))
        self.assertEqual(e["miniapp_seen_ts"],900)
        self.assertEqual(e["last_active_ts"],1234567890)
    def test_privacy_flags_independently_hide_public_presence(self):
        for flag in ("profile_public","show_activity","show_online","show_miniapp_presence"):
            e={"miniapp_seen_ts":900,"privacy":{flag:False}}
            self.assertIsNone(I.miniapp_presence(e))
            self.assertEqual(I.miniapp_presence(e,self_view=True),900)


class PresenceAPI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.b=FakeB();self.api=W.KumarWebApi(self.b)
        self.api.snapshot=lambda tg:{"id":tg["id"],"balance":self.b.get_user_economy(tg["id"])["balance"]}
        self.api._save=AsyncMock()
        self.api._badges=lambda e:["test"]
        self.limiter=W.RateLimiter(limit=1000,window=10)
    async def asyncTearDown(self):
        t=self.api._presence_save_task
        if t and not t.done():
            t.cancel()
            await asyncio.gather(t,return_exceptions=True)
    async def request(self,method,name,body,header):
        with patch.object(W.NY,"active",return_value=False),patch.object(W,"sync"):
            return await W.dispatch(self.api,self.limiter,method,name,header,body)

    async def test_only_authenticated_me_updates_real_presence_and_batched_save(self):
        status,_=await self.request("GET","me",{},"tma forged")
        self.assertEqual(status,401)
        self.assertNotIn("miniapp_seen_ts",self.b.get_user_economy(1))
        status,_=await self.request("GET","me",{"uid":2,"miniapp_seen_ts":1},auth(1))
        self.assertEqual(status,200)
        first=self.b.get_user_economy(1)["miniapp_seen_ts"]
        self.assertEqual(first%300,0)
        self.assertNotIn("miniapp_seen_ts",self.b.get_user_economy(2))
        task=self.api._presence_save_task
        status,_=await self.request("GET","me",{},auth(2))
        self.assertEqual(status,200)
        self.assertIs(self.api._presence_save_task,task) # coalesced whole-server flush

    async def test_shared_rating_cache_never_leaks_admin_private_rows(self):
        self.b.get_user_economy(2)["privacy"]={"profile_public":False}
        self.b.get_user_economy(3)["privacy"]={"show_stats":False}
        self.b.get_user_economy(4)["privacy"]={"show_miniapp_presence":False}
        self.b.get_user_economy(4)["miniapp_seen_ts"]=900
        self.b.get_user_economy(5)["miniapp_seen_ts"]=900
        first=await self.api.get_rating({"id":1},{})
        second=await self.api.get_rating({"id":6},{})
        self.assertTrue(second.get("cached"))
        for result in (first,second):
            rows={r["id"]:r for r in result["top"]}
            self.assertNotIn(2,rows)
            self.assertNotIn(3,rows)
            self.assertTrue(all(r["balance"] is None for r in rows.values()))
            self.assertNotIn("miniapp_seen_ts",rows[4])
            self.assertEqual(rows[5]["miniapp_seen_ts"],900)
            self.assertNotIn("privacy",rows[5])
        await self.api.act_privacy({"id":5},{"show_miniapp_presence":False})
        fresh=await self.api.get_rating({"id":6},{})
        self.assertNotIn("miniapp_seen_ts",next(r for r in fresh["top"] if r["id"]==5))

    async def test_ranking_only_resolves_top_30_and_keeps_other_ranks(self):
        for uid in range(10,50):
            self.b.root["economy"][str(uid)]={"authority":uid,"balance":uid,"privacy":{}}
        actual=I.public_user
        with patch("kumar_identity.public_user",wraps=actual) as read:
            result=await self.api.get_rating({"id":10},{})
            self.assertEqual(read.call_count,30)
            self.assertEqual(len(result["top"]),30)
            self.assertEqual(result["rank"],40)
            self.assertEqual(result["total"],46)

    async def test_direct_public_profile_respects_presence_optout_even_for_admin(self):
        e=self.b.get_user_economy(4);e["miniapp_seen_ts"]=900;e["privacy"]={"show_miniapp_presence":False}
        self.assertNotIn("miniapp_seen_ts",I.public_user(self.b,4,viewer_id=1,econ=e))
        self.assertEqual(I.public_user(self.b,4,viewer_id=4,econ=e)["miniapp_seen_ts"],900)


if __name__=="__main__":
    unittest.main()
