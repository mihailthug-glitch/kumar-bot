import asyncio
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as T
from unittest.mock import patch, AsyncMock

import kumar_ultra_agent as U


class Draft:
    raw_text=""
    def __init__(self):self.calls=[]
    async def set_message(self,text,**kw):
        self.calls.append(text)
        return True

class Dialog:
    def __init__(self,id,name,username="",bot=False):
        self.id=id;self.name=name;self.input_entity=f"peer:{id}"
        self.entity=T(username=username,bot=bot,broadcast=False)
        self.draft=Draft()

class Client:
    def __init__(self):
        self.dialogs=[Dialog(1,"Тестовый контакт","test_friend"),Dialog(2,"Другой","another")]
        self.calls=[]
        self.connected=True
        self.fail=False
    def is_connected(self):return self.connected
    async def get_dialogs(self,**kw):return self.dialogs
    async def send_message(self,peer,text,**kw):
        self.calls.append(("send",peer,text,kw))
        if self.fail:raise TimeoutError()
        return T(id=7)
    async def edit_folder(self,peer,folder):
        self.calls.append(("folder",peer,folder))
        return True
    async def send_read_acknowledge(self,peer):
        self.calls.append(("read",peer))
        return True

class B:
    def __init__(self):
        self.client=Client()
        self.econs={99:{"os_plan":"ultra"},98:{"os_plan":"ultra"}}
        self.records={"99":{"enabled":True,"web_messenger_enabled":False,"ultra_agent_enabled":True,"telegram_user_id":99},
                      "98":{"enabled":True,"web_messenger_enabled":False,"ultra_agent_enabled":True,"telegram_user_id":98}}
        self.ACCOUNT_AI=T(clients={99:self.client,98:Client()},_records=lambda:self.records)
    def get_user_economy(self,uid):return self.econs[uid]
    async def save_memory_to_storage(self,**kw):return True


class UltraAgentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.agent=U.Agent();self.b=B()
        self.release=patch.object(U,"RELEASE_START",0);self.release.start()
    async def asyncTearDown(self):self.release.stop()
    async def plan(self,steps,uid=99):
        ai=AsyncMock(return_value=json.dumps({"steps":steps}))
        self.agent.planner=ai
        out=await self.agent.plan(self.b,uid,"Тестовая команда пользователя")
        self.assertEqual(ai.await_args.args[2],"Тестовая команда пользователя")
        self.assertNotIn("test_friend",ai.await_args.args[1])
        return out
    async def test_real_chain_review_then_execute_and_no_replay(self):
        steps=[{"action":"find_chat","target":"@test_friend"},
               {"action":"draft_message","target":"@test_friend","text":"Тестовый черновик"},
               {"action":"send_message","target":"@another","text":"Тест"},
               {"action":"save_note","text":"Заметка"},
               {"action":"archive_chat","target":"@test_friend"}]
        p=await self.plan(steps)
        self.assertEqual(p["state"],"review")
        self.assertEqual(self.b.client.calls,[])
        self.assertEqual(self.b.client.dialogs[0].draft.calls,[])
        self.assertNotIn("peer",p["steps"][0])
        self.assertIn("@test_friend",p["steps"][0]["target"])
        r=await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(r["state"],"done")
        self.assertEqual(len(r["results"]),5)
        self.assertEqual(self.b.client.dialogs[0].draft.calls,["Тестовый черновик"])
        self.assertEqual([x[0] for x in self.b.client.calls],["send","send","folder"])
        self.assertEqual(self.b.client.calls[0][1],"peer:2")
        self.assertEqual(self.b.client.calls[1][1],"me")
        await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(len(self.b.client.calls),3)
    async def test_mark_read_and_unarchive(self):
        p=await self.plan([{"action":"mark_read","target":"@test_friend"},{"action":"unarchive_chat","target":"@another"}])
        self.assertEqual(self.b.client.calls,[])
        result=await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(result["state"],"done")
        self.assertEqual(self.b.client.calls,[("read","peer:1"),("folder","peer:2",0)])

    async def test_schedule_and_reminder(self):
        future=datetime.fromtimestamp(U.time.time()+3600,timezone.utc).isoformat()
        p=await self.plan([{"action":"schedule_message","target":"@test_friend","text":"Встреча","schedule_at":future},
                           {"action":"reminder","text":"Не забыть","schedule_at":future}])
        self.assertIn("Польша",p["steps"][0]["schedule_label"])
        r=await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(r["state"],"done")
        self.assertTrue(all(call[3].get("schedule") for call in self.b.client.calls))
    async def test_wrong_user_wrong_token_and_cancel(self):
        p=await self.plan([{"action":"send_message","target":"@test_friend","text":"Тест"}])
        with self.assertRaises(U.AgentError):await self.agent.execute(self.b,98,p["plan_id"])
        with self.assertRaises(U.AgentError):await self.agent.execute(self.b,99,"wrong")
        self.agent.cancel(self.b,99,p["plan_id"])
        r=await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(r["state"],"cancelled")
        self.assertEqual(self.b.client.calls,[])
    async def test_agent_permission_independent_of_web_messenger(self):
        rec=self.b.records["99"]
        rec["ultra_agent_enabled"]=False
        rec["web_messenger_enabled"]=True
        with self.assertRaises(U.AgentError):
            await self.plan([{"action":"save_note","text":"Тест"}])
        with self.assertRaises(U.AgentError):
            await self.agent.set_access(self.b,99,True,confirm=False)
        rec["web_messenger_enabled"]=False
        self.assertEqual(await self.agent.set_access(self.b,99,True,confirm=True),{"enabled":True})
        self.assertFalse(rec["web_messenger_enabled"])
        p=await self.plan([{"action":"save_note","text":"Тест"}])
        self.assertEqual(await self.agent.set_access(self.b,99,False),{"enabled":False})
        self.assertEqual(self.agent.sessions[99].state,"cancelled")
        with self.assertRaises(U.AgentError):await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(self.b.client.calls,[])

    async def test_permission_and_account_recheck(self):
        self.b.econs[99]["os_plan"]="free"
        with self.assertRaises(U.AgentError):await self.plan([{"action":"save_note","text":"Тест"}])
        self.b.econs[99]["os_plan"]="ultra"
        self.b.records["99"]["web_messenger_enabled"]=True
        self.b.records["99"]["ultra_agent_enabled"]=False
        with self.assertRaises(U.AgentError):await self.plan([{"action":"save_note","text":"Тест"}])
        self.b.records["99"]["ultra_agent_enabled"]=True
        self.b.records["99"]["web_messenger_enabled"]=False
        p=await self.plan([{"action":"save_note","text":"Тест"}])
        self.b.ACCOUNT_AI.clients[99]=Client()
        with self.assertRaises(U.AgentError):await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(self.b.client.calls,[])
    async def test_ambiguous_stale_name_or_draft_stops(self):
        self.b.client.dialogs.append(Dialog(3,"Тестовый контакт","duplicate"))
        with self.assertRaises(U.AgentError):await self.plan([{"action":"send_message","target":"Тестовый контакт","text":"Тест"}])
        p=await self.plan([{"action":"send_message","target":"@test_friend","text":"Тест"}])
        self.b.client.dialogs[0].name="Изменён"
        r=await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(r["state"],"stopped")
        self.assertEqual(self.b.client.calls,[])
        self.b.client.dialogs[0].draft.raw_text="Существующий черновик"
        with self.assertRaises(U.AgentError):await self.plan([{"action":"draft_message","target":"@test_friend","text":"Новый"}])
    async def test_uncertain_send_stops_no_retry(self):
        p=await self.plan([{"action":"send_message","target":"@test_friend","text":"Тест"},
                           {"action":"save_note","text":"Не выполнять"}])
        self.b.client.fail=True
        r=await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(r["state"],"stopped")
        self.assertEqual(r["results"][0]["status"],"unknown")
        await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(len(self.b.client.calls),1)
    async def test_stop_after_current_step(self):
        p=await self.plan([{"action":"send_message","target":"@test_friend","text":"Первое"},
                           {"action":"save_note","text":"Не выполнять"}])
        entered=asyncio.Event()
        release=asyncio.Event()
        original=self.b.client.send_message
        async def hold(*args,**kw):
            entered.set()
            await release.wait()
            return await original(*args,**kw)
        self.b.client.send_message=hold
        task=asyncio.create_task(self.agent.execute(self.b,99,p["plan_id"]))
        await entered.wait()
        self.agent.cancel(self.b,99,p["plan_id"])
        release.set()
        result=await task
        self.assertEqual(result["state"],"stopped")
        self.assertEqual(len(self.b.client.calls),1)
        self.assertEqual(result["results"][0]["status"],"done")
        self.assertEqual(result["results"][1]["status"],"stopped")

    async def test_unsupported_steps_mass_send_bot_dot_command_and_expiry(self):
        with self.assertRaises(U.AgentError):await self.plan([{"action":"delete_chat","target":"@test_friend"}])
        with self.assertRaises(U.AgentError):await self.plan([{"action":"send_message","target":"@test_friend","text":".автоответчик"}])
        with self.assertRaises(U.AgentError):await self.plan([{"action":"send_message","target":"@test_friend","text":"Тест"}]*3)
        self.b.client.dialogs.append(Dialog(4,"Bot","some_bot",True))
        with self.assertRaises(U.AgentError):await self.plan([{"action":"send_message","target":"@some_bot","text":"Тест"}])
        p=await self.plan([{"action":"save_note","text":"Тест"}])
        self.agent.sessions[99].created-=U.PLAN_TTL+1
        with self.assertRaises(U.AgentError):await self.agent.execute(self.b,99,p["plan_id"])
        self.assertEqual(self.b.client.calls,[])

if __name__=="__main__":
    unittest.main()
