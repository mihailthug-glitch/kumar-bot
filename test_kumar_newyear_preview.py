import unittest
from unittest.mock import patch
import kumar_newyear_preview as P
import kumar_newyear_event as N

class PreviewTests(unittest.TestCase):
    def setUp(self):
        P._PREVIEW=None
        self.original_dirty=N._dirty
    def tearDown(self):
        P._PREVIEW=None
        self.assertEqual(N._dirty,self.original_dirty)
    def call(self,action,**kw):
        return P.handle(99,99,{"action":action,**kw},clock=lambda:N.START-100)
    def test_owner_only_and_deadline(self):
        with self.assertRaises(PermissionError):
            P.handle(98,99,{"action":"me"},clock=lambda:N.START-100)
        self.assertIsNone(P._PREVIEW)
        self.assertTrue(self.call("me")["me"]["preview"])
        with self.assertRaises(P.PreviewError):
            P.handle(99,99,{"action":"me"},clock=lambda:N.START)
        self.assertIsNone(P._PREVIEW)
    def test_real_game_logic_on_fake_economy_and_reset(self):
        me=self.call("me")["me"]
        self.assertEqual(me["balance"],55500)
        self.assertEqual(me["authority"],5009)
        self.assertTrue(me["newyear"]["gift"])
        self.assertEqual(me["limited_title"],N.TITLE)
        self.call("game",game_action="start")
        with self.assertRaises(N.EventError):
            self.call("game",game_action="claim")
        P._PREVIEW.base-=11
        result=self.call("game",game_action="claim")
        self.assertEqual(result["me"]["balance"],56500)
        self.assertEqual(result["me"]["newyear"]["spoons"],1)
        self.assertEqual(self.call("reset")["me"]["balance"],55500)
    def test_random_present_in_preview_is_isolated_and_resets(self):
        first=self.call("game",game_action="present")["me"]
        self.assertIsNotNone(first["newyear"]["present"])
        repeated=self.call("game",game_action="present")["me"]
        self.assertEqual(repeated["balance"],first["balance"])
        self.assertEqual(repeated["authority"],first["authority"])
        self.assertIsNone(self.call("reset")["me"]["newyear"]["present"])

    def test_simulated_agent_permission_plan_execution_and_no_real_calls(self):
        self.assertFalse(self.call("os")["os"]["ultra_agent_enabled"])
        with self.assertRaises(P.PreviewError):
            self.call("agent",agent_action="enable")
        self.call("agent",agent_action="enable",confirm=True)
        self.assertTrue(self.call("os")["os"]["ultra_agent_enabled"])
        p=self.call("agent",agent_action="plan",instruction="Тестовая задача")["agent"]
        self.assertEqual(p["state"],"review")
        self.assertEqual(self.call("agent",agent_action="execute",plan_id=p["plan_id"])["agent"]["state"],"review")
        r=self.call("agent",agent_action="execute",plan_id=p["plan_id"],confirm=True)["agent"]
        self.assertEqual(r["state"],"done")
        self.assertTrue(all("ДЕМО" in a["msg"] for a in r["results"]))
        self.call("agent",agent_action="disable")
        self.assertFalse(self.call("os")["os"]["ultra_agent_enabled"])
    def test_preview_other_operations_rejected(self):
        with self.assertRaises(P.PreviewError):
            self.call("transfer")
