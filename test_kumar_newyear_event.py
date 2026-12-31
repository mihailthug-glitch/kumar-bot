import asyncio
import copy
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import kumar_newyear_event as N
import kumar_os_core as O
import kumar_holiday_2027 as H

class PlayerTests(unittest.TestCase):
    def make(self, plan="free"):
        e={"balance":5500,"authority":10,"os_plan":plan,"custom_title":"My title",
           "donor_tier":4,"items":["bike"]}
        O.ensure_os_fields(e,111)
        return e
    def test_schedule(self):
        z=ZoneInfo("Europe/Warsaw")
        self.assertEqual(N.START,datetime(2026,12,31,23,58,tzinfo=z).timestamp())
        self.assertEqual(N.END,datetime(2027,1,4,0,0,tzinfo=z).timestamp())
        self.assertLess(N.NOTICE_END,N.MIDNIGHT)
        self.assertFalse(N.active(N.START-1))
        self.assertTrue(N.active(N.START))
        self.assertFalse(N.active(N.END))
    def test_gift_exact_once_with_persistence(self):
        e=self.make("pro")
        before=copy.deepcopy(e)
        self.assertFalse(N.grant(e,N.START-1))
        self.assertEqual(e,before)
        self.assertTrue(N.grant(e,N.START))
        self.assertEqual((e["balance"],e["authority"]),(55500,5009))
        self.assertEqual(N.limited_title(e),"🎄Легенда 2026")
        self.assertEqual(e["custom_title"],"My title")
        self.assertEqual(e["items"],["bike"])
        self.assertEqual(e["donor_tier"],4)
        self.assertEqual(O.get_plan(e),"ultra")
        self.assertEqual(e[N.PROMO]["expires"],N.START+30*86400)
        e=copy.deepcopy(e)
        self.assertFalse(N.grant(e,N.START+1000))
        self.assertEqual((e["balance"],e["authority"]),(55500,5009))
        self.assertEqual(e["ledger"][-1]["money"],50000)
    def test_permanent_ultra_and_later_admin_grant_preserved(self):
        e=self.make("ultra")
        self.assertTrue(N.grant(e,N.START))
        self.assertNotIn(N.PROMO,e)
        self.assertFalse(N.expire_ultra(e,N.END+N.ULTRA_SECONDS))
        self.assertEqual(O.get_plan(e),"ultra")
        e=self.make("free");N.grant(e,N.START)
        O.set_plan(e,"ultra",by_admin=True,admin_id=1)
        self.assertNotIn(N.PROMO,e)
        self.assertFalse(N.expire_ultra(e,N.END+N.ULTRA_SECONDS))
        self.assertEqual(O.get_plan(e),"ultra")
    def test_trial_expiry_restores_pro_and_title_stays(self):
        e=self.make("pro");N.grant(e,N.START)
        e["os_theme"]="aurora_ultra"
        self.assertFalse(N.expire_ultra(e,N.START+N.ULTRA_SECONDS-1))
        self.assertTrue(N.expire_ultra(e,N.START+N.ULTRA_SECONDS))
        self.assertEqual(O.get_plan(e),"pro")
        self.assertEqual(e["os_theme"],"kumar_dark")
        self.assertEqual(N.limited_title(e),N.TITLE)
        self.assertEqual(e["balance"],55500)
    def test_lazy_expiry(self):
        e=self.make("free");N.grant(e,N.START)
        with patch("kumar_newyear_event.time.time",return_value=N.START+N.ULTRA_SECONDS):
            self.assertEqual(O.get_plan(e),"free")
        self.assertNotIn(N.PROMO,e)
    def test_game_ten_seconds_ten_spoons_daily_and_restarts(self):
        e=self.make();now=N.MIDNIGHT+60;N.grant(e,now)
        initial=e["balance"]
        for i in range(10):
            N.play(e,"start",now)
            N.play(e,"start",now+1)
            self.assertEqual(N.view(e,now)["ready_at"],now+10)
            with self.assertRaises(N.EventError):N.play(e,"claim",now+9.99)
            e=copy.deepcopy(e)
            N.play(e,"claim",now+10)
            with self.assertRaises(N.EventError):N.play(e,"claim",now+11)
            now+=12
        self.assertEqual(N.view(e,now)["spoons"],10)
        self.assertEqual(e["balance"],initial+10000)
        with self.assertRaises(N.EventError):N.play(e,"start",now)
        newday=N.MIDNIGHT+86400+30
        self.assertEqual(N.view(e,newday)["spoons"],0)
        N.play(e,"start",newday)
        N.play(e,"claim",newday+10)
        self.assertEqual(e["balance"],initial+11000)
    def test_random_present_once_per_player_even_after_reload_and_day_change(self):
        e=self.make();N.grant(e,N.START)
        money,auth=e["balance"],e["authority"]
        result=N.open_present(e,N.MIDNIGHT+5,choose=lambda items:("napas",5000))
        self.assertIn("5 000",result["msg"])
        self.assertEqual(e["balance"],money+5000)
        self.assertEqual(e["authority"],auth)
        reloaded=copy.deepcopy(e)
        result=N.open_present(reloaded,N.MIDNIGHT+86400+30,choose=lambda items:("authority",500))
        self.assertEqual(reloaded,e)
        self.assertEqual(result["newyear"]["present"]["amount"],5000)
        with self.assertRaises(N.EventError):N.open_present(e,N.END)
    def test_present_authority_reward_and_bad_choice(self):
        e=self.make();N.grant(e,N.START)
        initial=e["authority"]
        with self.assertRaises(N.EventError):N.open_present(e,N.START,choose=lambda items:("napas",999999999))
        self.assertIsNone(N.view(e,N.START)["present"])
        N.open_present(e,N.START,choose=lambda items:("authority",250))
        self.assertEqual(e["authority"],initial+250)
        self.assertEqual(N.view(e,N.START)["present"]["kind"],"authority")

    def test_cross_day_and_expiry(self):
        e=self.make()
        with self.assertRaises(N.EventError):N.play(e,"start",N.START-1)
        with self.assertRaises(N.EventError):N.play(e,"start",N.MIDNIGHT-3)
        with self.assertRaises(N.EventError):N.play(e,"start",N.END-9)
        with self.assertRaises(N.EventError):N.play(e,"claim",N.END)
        newcomer=self.make();self.assertFalse(N.grant(newcomer,N.END))
    def test_aurora_access(self):
        from kumar_os_access_v4 import set_theme
        e=self.make("free")
        with patch("time.time",return_value=N.START):
            with self.assertRaises(PermissionError):set_theme(e,"aurora_ultra",111)
            N.grant(e,N.START)
            self.assertEqual(set_theme(e,"aurora_ultra",111),"aurora_ultra")


class FakeBot:
    OWNER_TELEGRAM_ID=99
    def __init__(self):
        self.LONG_TERM_MEMORY={"11":{"chat_meta":{"type":"private"}},"12":{"chat_meta":{"type":"private"}},
            "-4":{"chat_meta":{"type":"group"}},"_global":{"economy":{
            "11":{"balance":5500,"authority":10,"last_active_ts":10},
            "12":{"balance":5000,"authority":5,"last_active_ts":10,"os_settings":{"notify_os":False}},
            "13":{"balance":8000,"authority":30},
            "-9":{"balance":100,"authority":0}}}}
        self.calls=[]
        self.bot=self
        self.now=N.START
    def get_global_data(self):return self.LONG_TERM_MEMORY["_global"]
    def get_user_economy(self,uid,name=None):
        e=self.get_global_data()["economy"].setdefault(str(uid),{"balance":5500,"authority":10})
        O.ensure_os_fields(e,uid)
        return e
    async def send_message(self,**kw):
        self.calls.append((self.now,kw))
    async def sleep(self,sec):self.now+=sec
    async def save_memory_to_storage(self,**kw):return True

class CampaignTests(unittest.IsolatedAsyncioTestCase):
    async def test_initial_and_new_user_awards(self):
        b=FakeBot()
        self.assertEqual(N.sweep_existing(b,N.START-1),0)
        self.assertEqual(N.sweep_existing(b,N.START),3)
        self.assertEqual(b.get_user_economy(11)["balance"],55500)
        self.assertEqual(b.get_user_economy(12)["balance"],55000)
        self.assertEqual(b.get_user_economy(13)["balance"],58000)
        self.assertEqual(b.get_global_data()["economy"]["-9"]["balance"],100)
        self.assertEqual(N.sweep_existing(b,N.START+5),0)
        self.assertTrue(N.award_user(b,14,"New",N.MIDNIGHT+1))
        self.assertFalse(N.award_user(b,14,"New",N.MIDNIGHT+2))
        self.assertFalse(N.award_user(b,17,"Late",N.END))
        self.assertNotIn("17",b.get_global_data()["economy"])
    async def test_notice_private_only_before_video_and_no_duplicates(self):
        b=FakeBot()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"private"/"notice.sqlite3"
            b.now=N.START-1
            await N.notice(b,path=path,clock=lambda:b.now,sleep=b.sleep)
            self.assertEqual(b.calls,[])
            b.now=N.START
            await N.notice(b,path=path,clock=lambda:b.now,sleep=b.sleep)
            self.assertEqual([x[1]["chat_id"] for x in b.calls],[11,99])
            self.assertTrue(all(ts<N.MIDNIGHT for ts,_ in b.calls))
            self.assertEqual(b.calls[0][1]["text"],N.NOTICE.replace("Легенды",'<a href="tg://user?id=11">Легенда</a>',1))
            self.assertEqual(b.calls[0][1]["parse_mode"],"HTML")
            self.assertIsNone(b.calls[-1][1]["parse_mode"])
            await N.notice(b,path=path,clock=lambda:b.now,sleep=b.sleep)
            self.assertEqual(len(b.calls),2)
    async def test_notice_cutoff(self):
        b=FakeBot();b.now=N.NOTICE_END
        with tempfile.TemporaryDirectory() as d:
            await N.notice(b,path=Path(d)/"private"/"notice.sqlite3",clock=lambda:b.now,sleep=b.sleep)
        self.assertEqual(b.calls,[])

if __name__=="__main__":
    unittest.main()
