import asyncio
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as T
from unittest.mock import AsyncMock
import kumar_ultra_qa as Q
import kumar_ultra_agent as U
import kumar_newyear_event as N

class QA(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        Q.LIVE=None
        Q.STATUS.update(state="pending",checked_at=0,steps=0)
        self.client=T(is_connected=lambda:True,get_me=AsyncMock(return_value=T(id=99)),send_message=AsyncMock(return_value=T(id=7)))
        self.B=T(OWNER_TELEGRAM_ID=99,ACCOUNT_AI=T(clients={99:self.client},_records=lambda:{"99":{"enabled":True,"telegram_user_id":99}}))
    def clock(self):return N.START-600
    async def test_synthetic_provider_probe(self):
        future=datetime.fromtimestamp(U.time.time()+1800,timezone.utc).isoformat()
        planner=AsyncMock(return_value=json.dumps({"steps":[{"action":"save_note","text":"QA KUMAR NOTE"},{"action":"reminder","text":"QA KUMAR REMINDER","schedule_at":future}]}))
        # B deliberately lacks any Telegram access.
        await Q.provider_probe(T(),agent=U.Agent(planner=planner),clock=self.clock)
        self.assertEqual(Q.health()["state"],"passed")
        self.assertEqual(Q.health()["steps"],2)
        self.assertEqual(planner.await_args.args[2],Q.PROBE_COMMAND)
        self.assertNotIn("NOTE",str(Q.health()))
    async def test_invalid_provider_chain(self):
        planner=AsyncMock(return_value='{"steps":[{"action":"save_note","text":"Wrong"}]}')
        await Q.provider_probe(T(),agent=U.Agent(planner=planner),clock=self.clock)
        self.assertEqual(Q.health()["state"],"invalid_chain")
    async def test_own_connection_and_confirmed_one_self_note(self):
        with self.assertRaises(PermissionError):await Q.live(self.B,98,{"action":"check"},clock=self.clock)
        check=await Q.live(self.B,99,{"action":"check"},clock=self.clock)
        self.assertEqual(check["connection"],"ready")
        self.client.send_message.assert_not_awaited()
        with self.assertRaises(Q.QAError):await Q.live(self.B,99,{"action":"send","token":check["token"]},clock=self.clock)
        self.client.send_message.assert_not_awaited()
        body={"action":"send","token":check["token"],"confirm":True}
        self.assertEqual((await Q.live(self.B,99,body,clock=self.clock))["connection"],"sent")
        self.client.send_message.assert_awaited_once_with("me",Q.NOTE,parse_mode=None,link_preview=False)
        await Q.live(self.B,99,body,clock=self.clock)
        self.assertEqual(self.client.send_message.await_count,1)
    async def test_unknown_delivery_not_retried(self):
        r=await Q.live(self.B,99,{"action":"check"},clock=self.clock)
        self.client.send_message.side_effect=TimeoutError()
        body={"action":"send","token":r["token"],"confirm":True}
        self.assertEqual((await Q.live(self.B,99,body,clock=self.clock))["connection"],"unknown")
        await Q.live(self.B,99,body,clock=self.clock)
        self.assertEqual(self.client.send_message.await_count,1)
    async def test_wrong_account_and_release_cutoff(self):
        self.client.get_me.return_value=T(id=123)
        with self.assertRaises(Q.QAError):await Q.live(self.B,99,{"action":"check"},clock=self.clock)
        with self.assertRaises(Q.QAError):await Q.live(self.B,99,{"action":"check"},clock=lambda:N.START)

if __name__=="__main__":
    unittest.main()
