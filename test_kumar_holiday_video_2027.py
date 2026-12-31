import asyncio
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as T
from zoneinfo import ZoneInfo
import kumar_holiday_2027 as H
import kumar_holiday_video_2027 as V


class Bot:
    def __init__(self, clock):
        self.clock=clock
        self.calls=[]
    async def get_chat(self, uid):
        return T(id=uid, type="private", username={11:"Legend_11",12:None}.get(uid))
    async def get_chat_member(self, uid, owner):
        return T(user=T(id=owner),status="administrator" if uid==-1 else "member")
    async def send_video(self, **kw):
        self.calls.append((self.clock(),"video",kw))
    async def send_document(self, **kw):
        self.calls.append((self.clock(),"document",kw))
    async def send_message(self, **kw):
        self.calls.append((self.clock(),"text",kw))


class Message:
    def __init__(self, uid=99, chat="private", video=None, document=None):
        self.from_user=T(id=uid)
        self.chat=T(type=chat)
        self.video=video
        self.document=document
        self.answers=[]
    async def answer(self,text,**kw):
        self.answers.append(text)


class VideoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"private"/"video.sqlite3"
        self.now=V.START-300
        self.bot=Bot(lambda:self.now)
        self.memory={
            "11":{"chat_meta":{"type":"private","title":"Old (@oldname)"}},
            "12":{"chat_meta":{"type":"private"}},
            "-1":{"chat_meta":{"type":"supergroup"}},
            "-2":{"chat_meta":{"type":"group"}},
            "-3":{"chat_meta":{"type":"channel"}},
            "_global":{"economy":{"13":{"welcomed_v1":True,"os_settings":{"notify_os":False}}}},
        }
        self.app=T(bot=self.bot,LONG_TERM_MEMORY=self.memory,OWNER_TELEGRAM_ID=99)
    async def asyncTearDown(self):
        self.tmp.cleanup()
    async def sleep(self,sec):
        self.now+=sec
        await asyncio.sleep(0)
    async def upload(self, msg=None):
        msg=msg or Message(video=T(file_id="uploaded-video"))
        await V.owner_command(msg, owner_id=99, action="upload", path=self.path,clock=lambda:self.now)
        return msg
    async def run_campaign(self):
        await V.run(self.app,path=self.path,clock=lambda:self.now,sleep=self.sleep)
    async def test_video_midnight_and_text_five_minutes_later(self):
        expected=datetime(2027,1,1,0,0,tzinfo=ZoneInfo("Europe/Warsaw")).timestamp()
        self.assertEqual(V.START,expected)
        self.assertEqual(H.START,expected+300)
        msg=await self.upload()
        self.assertIn("00:00",msg.answers[0])
        await self.run_campaign()
        sent=[(ts,kw) for ts,kind,kw in self.bot.calls if kind=="video"]
        self.assertEqual({kw["chat_id"] for _,kw in sent},{11,12,-1})
        self.assertGreaterEqual(sent[0][0],expected)
        self.assertLess(sent[0][0],expected+1)
        self.assertTrue(all(ts>=V.START and kw["video"]=="uploaded-video" and kw["disable_notification"] is False for ts,kw in sent))
        caps={kw["chat_id"]:kw["caption"] for _,kw in sent}
        self.assertIn("@Legend_11",caps[11])
        self.assertIn('<a href="tg://user?id=12">легенда района</a>',caps[12])
        self.assertEqual(next(kw["parse_mode"] for _,kw in sent if kw["chat_id"]==12),"HTML")
        self.assertNotIn("@",caps[-1])
        self.assertNotIn("tg://",caps[-1])
        await self.run_campaign()
        self.assertEqual(len(self.bot.calls),4)
    async def test_upload_restricted_to_owner_private_and_before_start(self):
        await self.upload(Message(uid=100,video=T(file_id="wrong")))
        await self.upload(Message(chat="group",video=T(file_id="wrong")))
        self.assertFalse(self.path.exists())
        await self.upload()
        self.now=V.START
        await self.upload(Message(video=T(file_id="wrong")))
        l=H.Ledger(self.path)
        self.assertEqual(l.get("media_id"),"uploaded-video")
        l.close()
    async def test_no_upload_never_sends_video(self):
        await self.run_campaign()
        self.assertEqual(len(self.bot.calls),1)
        self.assertIn("видео не загружено",self.bot.calls[0][2]["text"])
        await self.run_campaign()
        self.assertEqual(len(self.bot.calls),1)
    async def test_cancel_independent(self):
        await self.upload()
        await V.owner_command(Message(),owner_id=99,action="cancel",path=self.path,clock=lambda:self.now)
        await self.run_campaign()
        self.assertEqual(self.bot.calls,[])
    async def test_mp4_document_and_unknown_resume(self):
        await self.upload(Message(document=T(file_id="mp4",mime_type="video/mp4")))
        l=H.Ledger(self.path)
        l.seed([11,12])
        self.assertEqual(l.claim(),11)
        l.close()
        self.now=V.START+1
        await self.run_campaign()
        self.assertEqual([x[1] for x in self.bot.calls],["document","text"])
        self.assertEqual(self.bot.calls[0][2]["chat_id"],12)
        self.assertEqual(self.bot.calls[0][2]["document"],"mp4")
    async def test_expired_no_send(self):
        self.now=V.END+1
        await self.run_campaign()
        self.assertEqual(self.bot.calls,[])
    async def test_club_separate_schedule_media_and_ledger(self):
        club_path=self.path.with_name(V.CLUB.ledger_name)
        self.assertEqual(V.default_path().name,"holiday-video-2027.sqlite3")
        self.assertNotEqual(V.default_path(V.CLUB),V.default_path())
        await self.upload()
        msg=Message(video=T(file_id="club-video"))
        await V.owner_command(msg,owner_id=99,action="upload",path=club_path,clock=lambda:self.now,campaign=V.CLUB)
        self.assertIn("02:00",msg.answers[0])
        expected=datetime(2027,1,1,2,0,tzinfo=ZoneInfo("Europe/Warsaw")).timestamp()
        self.assertEqual(V.CLUB.start,expected)
        self.assertEqual(V.CLUB.end,expected+1800)
        await self.run_campaign()
        self.now=H.START
        await V.run(self.app,path=club_path,clock=lambda:self.now,sleep=self.sleep,campaign=V.CLUB)
        videos=[(ts,kw) for ts,kind,kw in self.bot.calls if kind=="video"]
        first=[(ts,kw) for ts,kw in videos if kw["video"]=="uploaded-video"]
        second=[(ts,kw) for ts,kw in videos if kw["video"]=="club-video"]
        self.assertEqual(len(first),3)
        self.assertEqual(len(second),3)
        self.assertTrue(all(ts>=V.START and ts<V.END for ts,_ in first))
        self.assertTrue(all(ts>=expected and ts<V.CLUB.end for ts,_ in second))
        self.assertTrue(all("всё только начинается" in kw["caption"] for _,kw in second))
        self.assertIn("@Legend_11",next(kw["caption"] for _,kw in second if kw["chat_id"]==11))
        await V.run(self.app,path=club_path,clock=lambda:self.now,sleep=self.sleep,campaign=V.CLUB)
        self.assertEqual(len(self.bot.calls),8)

    async def test_club_cancel_does_not_cancel_midnight_video(self):
        club_path=self.path.with_name(V.CLUB.ledger_name)
        await self.upload()
        await V.owner_command(Message(video=T(file_id="club-video")),owner_id=99,action="upload",path=club_path,clock=lambda:self.now,campaign=V.CLUB)
        await V.owner_command(Message(),owner_id=99,action="cancel",path=club_path,clock=lambda:self.now,campaign=V.CLUB)
        await V.run(self.app,path=club_path,clock=lambda:self.now,sleep=self.sleep,campaign=V.CLUB)
        self.assertEqual(self.bot.calls,[])
        await self.run_campaign()
        self.assertEqual(len(self.bot.calls),4)
