import asyncio
import tempfile
import types
import unittest
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

import kumar_holiday_2027 as H

T = types.SimpleNamespace

class TelegramRetryAfter(Exception):
    def __init__(self, sec):
        self.retry_after = sec

class TelegramForbiddenError(Exception):
    pass

class Bot:
    def __init__(self, clock):
        self.calls = []
        self.failure = {}
        self.clock = clock
    async def send_message(self, **kw):
        self.calls.append((self.clock(), kw))
        failure = self.failure.get(kw["chat_id"], [])
        if failure:
            raise failure.pop(0)
        return True

class OwnerMessage:
    def __init__(self, uid, kind="private"):
        self.from_user = T(id=uid)
        self.chat = T(type=kind)
        self.answers = []
    async def answer(self, text, **kw):
        self.answers.append(text)

class HolidayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/"private"/"holiday.sqlite3"
        self.now = H.START - 2
        self.bot = Bot(lambda:self.now)
        self.memory = {
            "11":{"chat_meta":{"type":"private"}},
            "12":{"chat_meta":{"type":"private"}},
            "-10":{"chat_meta":{"type":"group"}},
            "15":{"chat_meta":{"type":"unknown"}},
            "_global":{"economy":{
                "11":{"welcomed_v1":True},
                "12":{"last_active_ts":15},
                "13":{"last_active_ts":10},
                "14":{"welcomed_v1":True,"os_settings":{"notify_os":False}},
                "15":{"balance":10},
                "16":{"welcomed_v1":True,"os_settings":{"muted":["admin"]}},
                "17":{"welcomed_v1":True},
            }},
        }
        self.app=T(bot=self.bot,LONG_TERM_MEMORY=self.memory,OWNER_TELEGRAM_ID=99)
    async def asyncTearDown(self):
        self.tmp.cleanup()
    async def sleep(self, sec):
        self.now += max(0,sec)
        await asyncio.sleep(0)
    async def run_campaign(self):
        await H.run(self.app,path=self.path,clock=lambda:self.now,sleep=self.sleep)
    def test_recipients_private_only_deduplicated_and_opted_in(self):
        self.assertEqual(H.recipient_ids(self.memory),[11,12,13,17])
    async def test_warsaw_schedule_and_status(self):
        expected = datetime(2027,1,1,0,5,tzinfo=ZoneInfo("Europe/Warsaw")).timestamp()
        self.assertEqual(H.START,expected)
        self.assertEqual(H.END,expected+1800)
        self.now=expected-300
        msg=OwnerMessage(99)
        await H.owner_command(msg,owner_id=99,path=self.path,clock=lambda:self.now,memory=self.memory)
        self.assertIn("01.01.2027, 00:05",msg.answers[0])
        await self.run_campaign()
        self.assertEqual(self.bot.calls[0][0],expected)
    async def test_no_early_send_and_one_attempt_per_recipient(self):
        await self.run_campaign()
        self.assertEqual([x[1]["chat_id"] for x in self.bot.calls],[11,12,13,17,99])
        self.assertTrue(all(ts>=H.START for ts,_ in self.bot.calls))
        for _, kw in self.bot.calls[:-1]:
            uid=kw["chat_id"]
            self.assertEqual(kw["text"],H.TEXT.replace("легенда района",f'<a href="tg://user?id={uid}">легенда района</a>',1))
            self.assertEqual(kw["parse_mode"],"HTML")
        self.assertIsNone(self.bot.calls[-1][1]["parse_mode"])
        await self.run_campaign()
        self.assertEqual(len(self.bot.calls),5)
        l=H.Ledger(self.path)
        self.assertEqual(l.counts(),{"sent":4})
        l.close()
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
    async def test_cancel_before_start_and_permission(self):
        bad=OwnerMessage(42)
        await H.owner_command(bad,owner_id=99,cancel=True,path=self.path,clock=lambda:self.now)
        self.assertFalse(self.path.exists())
        group=OwnerMessage(99,"group")
        await H.owner_command(group,owner_id=99,cancel=True,path=self.path,clock=lambda:self.now)
        self.assertFalse(self.path.exists())
        good=OwnerMessage(99)
        await H.owner_command(good,owner_id=99,cancel=True,path=self.path,clock=lambda:self.now)
        self.assertIn("Отменено",good.answers[0])
        await self.run_campaign()
        self.assertEqual(self.bot.calls,[])
    async def test_restart_unknown_does_not_repeat_and_pending_resume(self):
        l=H.Ledger(self.path)
        l.seed([11,12,13,17])
        self.assertEqual(l.claim(),11)
        l.mark(11,"sent")
        self.assertEqual(l.claim(),12) # process lost the result
        l.close()
        self.now=H.START+30
        await self.run_campaign()
        self.assertEqual([x[1]["chat_id"] for x in self.bot.calls],[13,17,99])
        l=H.Ledger(self.path)
        self.assertEqual(l.counts(),{"sent":3,"unknown":1})
        l.close()
    async def test_flood_wait_honored_and_forbidden_skipped(self):
        self.bot.failure={11:[TelegramRetryAfter(2)],12:[TelegramForbiddenError()],13:[TimeoutError()]}
        await self.run_campaign()
        self.assertEqual([x[1]["chat_id"] for x in self.bot.calls],[11,11,12,13,17,99])
        self.assertGreaterEqual(self.bot.calls[1][0]-self.bot.calls[0][0],2.5)
        l=H.Ledger(self.path)
        self.assertEqual(l.counts(),{"sent":2,"blocked":1,"unknown":1})
        l.close()
    async def test_second_rate_limit_stops_campaign(self):
        self.bot.failure={11:[TelegramRetryAfter(2),TelegramRetryAfter(2)]}
        await self.run_campaign()
        self.assertEqual([x[1]["chat_id"] for x in self.bot.calls],[11,11,99])
        l=H.Ledger(self.path)
        self.assertEqual(l.counts(),{"failed":1,"expired":3})
        l.close()
    async def test_expired_deploy_never_sends(self):
        self.now=H.END+1
        await self.run_campaign()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.bot.calls,[])
    async def test_live_opt_out_is_respected(self):
        l=H.Ledger(self.path)
        l.seed([11,12])
        l.close()
        self.memory["_global"]["economy"]["12"]["os_settings"]={"notify_os":False}
        await self.run_campaign()
        self.assertEqual([x[1]["chat_id"] for x in self.bot.calls],[11,99])
        l=H.Ledger(self.path)
        self.assertEqual(l.counts(),{"sent":1,"skipped":1})
        l.close()
    async def test_instance_lock_loss_never_sends(self):
        await H.run(self.app,path=self.path,clock=lambda:self.now,sleep=self.sleep,can_send=lambda:False)
        self.assertEqual(self.bot.calls,[])

if __name__=="__main__":
    unittest.main()
