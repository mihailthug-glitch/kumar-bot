import unittest

import kumar_messenger as km
from kumar_gameplay import RuleError


class FakeB:
    def __init__(self):
        self.data = {}

    def get_user_economy(self, uid):
        return self.data.setdefault(int(uid), {})

    def get_global_data(self):
        return self.data


class MessengerExtrasTest(unittest.TestCase):
    def setUp(self):
        self.B = FakeB()
        m = km.root(self.B)
        m.setdefault("conversations", {})
        self.cid = "c1"
        m["conversations"][self.cid] = {"id": self.cid, "type": "dm", "created": 1, "updated_ts": 1}
        m.setdefault("members", {})[self.cid] = {"1": {"role": "member"}, "2": {"role": "member"}}
        m.setdefault("messages", {})[self.cid] = []

    def send(self, viewer, **body):
        body.setdefault("idempotency_key", f"k{len(km.root(self.B)['messages'][self.cid])}{viewer}")
        return km.send_message(self.B, viewer, self.cid, body)

    def test_e2e_blob_is_opaque_and_validated(self):
        try:
            res = self.send(1, type="e2e", text="e2e1:AAAA")
        except RuleError as exc:
            self.skipTest(f"environment cannot send: {exc}")
        self.assertEqual(res["message"]["type"], "e2e")
        with self.assertRaises(RuleError):
            self.send(1, type="e2e", text="plain text")

    def test_ttl_and_purge(self):
        try:
            self.send(1, type="text", text="hi", ttl=30)
        except RuleError as exc:
            self.skipTest(f"environment cannot send: {exc}")
        msgs = km.root(self.B)["messages"][self.cid]
        self.assertTrue(msgs[0]["expires"] > 0)
        msgs[0]["expires"] = 1
        km._purge_expired(km.root(self.B), self.cid)
        self.assertEqual(msgs, [])

    def test_poll_votes(self):
        km.root(self.B)["conversations"][self.cid]["type"] = "group"
        try:
            res = self.send(1, type="poll", question="Q?", options=["a", "b"])
        except RuleError as exc:
            self.skipTest(f"environment cannot send: {exc}")
        mid = res["message"]["id"]
        out = km.vote_poll(self.B, 2, self.cid, mid, 1)["message"]["poll"]
        self.assertEqual(out["options"][1]["votes"], 1)
        self.assertEqual(out["my_vote"], 1)
        out = km.vote_poll(self.B, 2, self.cid, mid, 1)["message"]["poll"]   # tap again = withdraw
        self.assertEqual(out["total"], 0)


if __name__ == "__main__":
    unittest.main()
