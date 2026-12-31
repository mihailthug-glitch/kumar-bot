import asyncio
import json
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from kumar_newyear import NewYearGreetings, target_for, clean, acceptable

NOW = datetime(2026, 12, 31, 14, 30, tzinfo=timezone.utc)
OWNER = 99
T = types.SimpleNamespace

def dialog(id, name, **opts):
    return T(is_user=opts.pop("is_user", True), name=name, entity=T(id=id, **opts))

def msg(text, out):
    return T(raw_text=text, out=out)

class Client:
    def __init__(self):
        self.sent = []
        self.pending = {}
        self.read = []
        self.fail = None
        self.dialogs = [dialog(1, "Друг"), dialog(2, "Коллега"), dialog(3, "Бот", bot=True),
                        dialog(4, "Группа", is_user=False), dialog(5, "Незнакомый"), dialog(OWNER, "Я")]
    async def iter_dialogs(self):
        for d in self.dialogs:
            yield d
    async def get_messages(self, peer, limit=40, scheduled=False):
        peer = getattr(peer, "id", peer)
        if scheduled:
            return self.pending.get(peer, [])
        self.read.append(peer)
        if peer == 5:
            return [msg("Привет", False)]
        return [msg(f"Увидимся {peer}", False), msg("Хорошего дня!", True), msg("код входа 123456", True)]
    async def send_message(self, peer, text, **kw):
        self.sent.append((peer, text, kw))
        if self.fail == peer:
            raise TimeoutError()
        m = T(id=len(self.sent), date=kw.get("schedule"), raw_text=text)
        if kw.get("schedule"):
            self.pending.setdefault(peer, []).append(m)
        return m
    async def get_input_entity(self, peer):
        return peer
    async def __call__(self, request):
        self.pending[request.peer] = [m for m in self.pending.get(request.peer, []) if m.id not in request.id]

class Bot:
    def __init__(self):
        self.sent = []
    async def send_message(self, uid, text, **kw):
        self.sent.append((uid, text, kw))

async def instant(_):
    await asyncio.sleep(0)

class NewYearTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = Client()
        self.bot = Bot()
        self.prompts = []
        self.n = 0
        self.clock = NOW
        async def ask(system, prompt, max_chars):
            self.prompts.append((system,prompt))
            self.n += 1
            return f"С Новым годом! Пусть этот год будет добрым, светлым и замечательным — вариант {self.n}."
        self.g = NewYearGreetings(OWNER, ask, self.bot, {OWNER:self.client}, directory=Path(self.tmp.name)/"private", clock=lambda:self.clock, pause=instant)
        self.edits = []
    async def asyncTearDown(self):
        await self.g.close()
        self.tmp.cleanup()
    async def edit(self, text):
        self.edits.append(text)
    async def cmd(self, args, uid=OWNER):
        await self.g.command(self.client, uid, args, self.edit)
    async def prepare(self):
        await self.cmd("")
        await self.g.task
    async def approved(self):
        await self.prepare()
        await self.cmd("статус")
    async def test_prepares_only_reciprocal_private_dialogs_no_send(self):
        await self.prepare()
        self.assertEqual(self.client.read,[1,2,5])
        self.assertEqual(set(self.g.load()["rows"]), {"1","2"})
        self.assertEqual(self.client.sent, [])
        self.assertEqual(len(self.prompts),2)
        self.assertNotIn("123456", str(self.prompts))
        self.assertEqual(self.g.path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(all(x[0] == OWNER for x in self.bot.sent))
        await self.cmd("запуск")
        self.assertIn("Сначала",self.edits[-1])
        self.assertEqual(self.client.sent, [])
    async def test_status_then_native_schedule_once_for_exact_midnight(self):
        await self.approved()
        self.assertTrue(self.g.load()["reviewed"])
        await self.cmd("запуск")
        await self.g.task
        self.assertEqual([x[0] for x in self.client.sent],[1,2])
        for _,_,kw in self.client.sent:
            self.assertEqual(kw["schedule"],datetime(2026,12,31,23,0,tzinfo=timezone.utc))
            self.assertIsNone(kw["parse_mode"])
        self.assertTrue(all(r["status"]=="scheduled" for r in self.g.load()["rows"].values()))
        await self.cmd("запуск")
        self.assertEqual(len(self.client.sent),2)
    async def test_unverified_send_never_retried(self):
        await self.approved()
        self.client.fail = 1
        await self.cmd("запуск")
        await self.g.task
        self.assertEqual(self.g.load()["rows"]["1"]["status"],"unknown")
        self.assertEqual(self.g.load()["rows"]["2"]["status"],"draft")
        self.client.fail = None
        await self.cmd("запуск")
        await self.g.task
        self.assertEqual([x[0] for x in self.client.sent],[1,2])
    async def test_late_launch_never_sends(self):
        await self.approved()
        self.clock = datetime(2026,12,31,22,59,0,tzinfo=timezone.utc)
        await self.cmd("запуск")
        self.assertEqual(self.client.sent,[])
    async def test_unauthorized_cannot_prepare_or_read(self):
        await self.cmd("",uid=100)
        self.assertEqual(self.g.load(),{})
        self.assertIn("владельцу",self.edits[-1])
    async def test_change_draft_requires_review(self):
        await self.approved()
        s = self.g.load()
        old = s["rows"]["1"]["text"]
        await self.g.change_row(self.client,s,"1")
        s = self.g.load()
        self.assertNotEqual(s["rows"]["1"]["text"],old)
        self.assertFalse(s["reviewed"])
        await self.cmd("запуск")
        self.assertEqual(self.client.sent,[])
    async def test_cancel_draft_only_selected(self):
        await self.approved()
        await self.g.cancel_row(self.client,self.g.load(),"1")
        self.assertEqual(self.g.load()["rows"]["1"]["status"],"cancelled")
        self.assertEqual(self.g.load()["rows"]["2"]["status"],"draft")
        self.assertEqual(self.client.sent,[])
    async def test_cancel_scheduled_rpc_only_exact_id(self):
        await self.approved()
        await self.cmd("запуск"); await self.g.task
        state = self.g.load()
        unrelated = T(id=500, date=target_for(NOW),raw_text="другое")
        self.client.pending[1].append(unrelated)
        class Delete:
            def __init__(self, peer, id):
                self.peer, self.id = peer, id
        m=types.ModuleType("telethon.tl.functions.messages")
        m.DeleteScheduledMessagesRequest=Delete
        with patch.dict(sys.modules,{"telethon.tl.functions.messages":m}):
            await self.g.cancel_row(self.client,state,"1")
        self.assertEqual(self.client.pending[1],[unrelated])
        self.assertEqual(len(self.client.pending[2]),1)
        self.assertEqual(self.g.load()["rows"]["1"]["status"],"cancelled")
    async def test_status_during_generation_cannot_approve_stale_snapshot(self):
        self.g.save(self.g.fresh(target_for(NOW)))
        release=asyncio.Event()
        async def pending():
            await release.wait()
            s=self.g.load()
            s["rows"]["1"]={"name":"Друг","text":"С Новым годом! Удачи и счастья.","status":"draft"}
            self.g.save(s)
        self.g.start_job(pending())
        async def finish(_):
            release.set()
            await self.g.task
        self.g.pause=finish
        await self.cmd("статус")
        self.assertFalse(self.g.load()["reviewed"])
        self.assertIn("1",self.g.load()["rows"])
    async def test_buttons_private_and_per_person(self):
        await self.approved()
        state = self.g.load()
        class Button:
            def __init__(self, **kw): self.__dict__.update(kw)
        class Markup:
            def __init__(self, **kw): self.__dict__.update(kw)
        aiogram=types.ModuleType("aiogram.types")
        aiogram.InlineKeyboardButton=Button
        aiogram.InlineKeyboardMarkup=Markup
        class Query:
            def __init__(self, uid, data):
                self.from_user=T(id=uid)
                self.data=data
                self.message=T(chat=T(id=uid,type="private"),edit_text=self.edit_text)
                self.answers=[]
            async def answer(self, text="", **kw): self.answers.append((text,kw))
            async def edit_text(self, text, **kw): pass
        with patch.dict(sys.modules,{"aiogram.types":aiogram}):
            await self.cmd("стоп")
            keyboard=self.bot.sent[-1][2]["reply_markup"].inline_keyboard
            self.assertEqual(len(keyboard),2)
            self.assertEqual(keyboard[0][0].callback_data,f"nyg:{state['token']}:stop:1")
            await self.g.callback(Query(100,keyboard[0][0].callback_data))
            self.assertEqual(self.g.load()["rows"]["1"]["status"],"draft")
            await self.g.callback(Query(OWNER,keyboard[0][0].callback_data))
            self.assertEqual(self.g.load()["rows"]["1"]["status"],"cancelled")
            self.assertEqual(self.g.load()["rows"]["2"]["status"],"draft")
            await self.cmd("изменить")
            keyboard=self.bot.sent[-1][2]["reply_markup"].inline_keyboard
            await self.g.callback(Query(OWNER,keyboard[0][0].callback_data))
            await self.g.task
            self.assertEqual(self.g.load()["rows"]["1"]["status"],"draft")
            self.assertFalse(self.g.load()["reviewed"])
    async def test_change_scheduled_cancels_old_then_requires_launch(self):
        await self.approved()
        await self.cmd("запуск"); await self.g.task
        state=self.g.load()
        old=state["rows"]["1"]["text"]
        class Delete:
            def __init__(self, peer, id): self.peer,self.id=peer,id
        module=types.ModuleType("telethon.tl.functions.messages")
        module.DeleteScheduledMessagesRequest=Delete
        with patch.dict(sys.modules,{"telethon.tl.functions.messages":module}):
            await self.g.change_row(self.client,state,"1")
        self.assertEqual(self.client.pending[1],[])
        self.assertEqual(len(self.client.pending[2]),1)
        self.assertNotEqual(self.g.load()["rows"]["1"]["text"],old)
        self.assertEqual(self.g.load()["rows"]["1"]["status"],"draft")
        self.assertFalse(self.g.load()["reviewed"])
        await self.cmd("запуск")
        self.assertEqual(len(self.client.sent),2)
        await self.cmd("статус")
        await self.cmd("запуск"); await self.g.task
        self.assertEqual([x[0] for x in self.client.sent],[1,2,1])
    def test_sanitization_and_validation(self):
        self.assertEqual(clean("password secret"),"")
        self.assertNotIn("12345678",clean("мой телефон +48 12345678"))
        self.assertNotIn("example.com",clean("https://example.com"))
        with self.assertRaises(ValueError):
            acceptable("С Новым годом! Открой https://example.com для поздравления!")
        with self.assertRaises(ValueError):
            acceptable("Сейчас не удалось получить ответ от AI-провайдеров")

if __name__ == "__main__":
    unittest.main()
