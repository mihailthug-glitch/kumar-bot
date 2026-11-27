"""Kumar World: награды за задания и события. Чистая логика, без aiogram и сети."""
import unittest
from datetime import datetime, timezone

import kumar_evolution as E
import kumar_world as KW
import kumar_world_economy as KWE
import kumar_world_rewards as KWR

PLACES = {"park": {"level": 2}, "bank": {"level": 3}, "school": {"level": 1}}
T0 = 1_000_000.0


def ts(day: str) -> float:
    return datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()


def fresh():
    root = {}
    st = E.ensure_state(root, T0)
    st["treasury"] = 777
    econ = {"balance": 100}
    KW.ensure_char(root, 1, PLACES, now=T0)
    return root, st, econ


def visit(root, uid, place, n, t=T0):
    """n реальных заходов в place через KW.move: каждый заход идёт после ухода в другое место."""
    other = "school" if place != "school" else "park"
    tt = t
    for _ in range(n):
        if KW._root(root)["chars"][str(uid)]["place"] != place:
            KW.move(root, uid, place, PLACES, now=tt, titles={})
            tt += KW.MOVE_COOLDOWN
        KW.move(root, uid, other, PLACES, now=tt, titles={})
        tt += KW.MOVE_COOLDOWN
    return root


class QuestTests(unittest.TestCase):
    def test_incomplete_quest_cannot_be_claimed_and_changes_nothing(self):
        root, st, econ = fresh()
        visit(root, 1, "bank", 2)
        with self.assertRaisesRegex(KWR.RewardError, "не выполнено"):
            KWR.claim_quest(root, econ, 1, "kw_q_bank3", "q1", T0)
        self.assertEqual(econ["balance"], 100)
        self.assertEqual(root["kumar_world"]["inventory"], {})

    def test_completed_quest_pays_items_and_napas_not_treasury(self):
        root, st, econ = fresh()
        visit(root, 1, "bank", 3)
        KWR.claim_quest(root, econ, 1, "kw_q_bank3", "q2", T0)
        self.assertEqual(econ["balance"], 100 + KWR.QUESTS["kw_q_bank3"]["napas"])
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_map": 1})
        self.assertEqual(st["treasury"], 777)  # казна не меняется

    def test_quest_is_claimed_only_once(self):
        root, st, econ = fresh()
        visit(root, 1, "bank", 3)
        KWR.claim_quest(root, econ, 1, "kw_q_bank3", "q3", T0)
        with self.assertRaisesRegex(KWR.RewardError, "уже получена"):
            KWR.claim_quest(root, econ, 1, "kw_q_bank3", "q4", T0)
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_map": 1})

    def test_repeated_transaction_does_not_pay_twice(self):
        root, st, econ = fresh()
        visit(root, 1, "bank", 3)
        KWR.claim_quest(root, econ, 1, "kw_q_bank3", "same", T0)
        again = KWR.claim_quest(root, econ, 1, "kw_q_bank3", "same", T0)
        self.assertEqual(again, {"duplicate": True})
        self.assertEqual(econ["balance"], 100 + KWR.QUESTS["kw_q_bank3"]["napas"])

    def test_full_inventory_blocks_claim_before_credit(self):
        root, st, econ = fresh()
        visit(root, 1, "bank", 3)
        bag = root["kumar_world"]["inventory"].setdefault("1", {})
        for i in range(KW.MAX_SLOTS):
            bag[f"kw_x_{i}"] = 1
        with self.assertRaisesRegex(KWR.RewardError, "полон"):
            KWR.claim_quest(root, econ, 1, "kw_q_bank3", "q5", T0)
        self.assertEqual(econ["balance"], 100)

    def test_unknown_quest_rejected(self):
        root, st, econ = fresh()
        with self.assertRaises(KWR.RewardError):
            KWR.claim_quest(root, econ, 1, "kw_q_nope", "q6", T0)


class EventTests(unittest.TestCase):
    EV = "kw_ev_winter"

    def test_outside_window_rejected(self):
        root, st, econ = fresh()
        with self.assertRaisesRegex(KWR.RewardError, "не идёт"):
            KWR.claim_event(root, econ, 1, self.EV, "e1", ts("2026-11-01"), "park")

    def test_must_be_at_event_place(self):
        root, st, econ = fresh()
        with self.assertRaisesRegex(KWR.RewardError, "в месте события"):
            KWR.claim_event(root, econ, 1, self.EV, "e2", ts("2026-12-10"), "bank")

    def test_participation_grants_once(self):
        root, st, econ = fresh()
        KWR.claim_event(root, econ, 1, self.EV, "e3", ts("2026-12-10"), "park")
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_lantern": 1})
        with self.assertRaisesRegex(KWR.RewardError, "уже получена"):
            KWR.claim_event(root, econ, 1, self.EV, "e4", ts("2026-12-11"), "park")
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_lantern": 1})
        self.assertEqual(st["treasury"], 777)

    def test_event_item_is_not_for_sale(self):
        root, st, econ = fresh()
        with self.assertRaises(KWE.WorldEconomyError):
            KWE.buy_item(root, st, econ, 1, "kw_lantern", "buy-l", T0)

    def test_view_marks_active_event(self):
        root, st, econ = fresh()
        active = KWR.quests_view(root, 1, ts("2026-12-10"))["events"][0]
        idle = KWR.quests_view(root, 1, ts("2026-11-01"))["events"][0]
        self.assertTrue(active["active"])
        self.assertFalse(idle["active"])


class ReportTests(unittest.TestCase):
    def test_report_counts_sources_and_flows(self):
        root, st, econ = fresh()
        econ["balance"] = 10_000
        KWE.buy_item(root, st, econ, 1, "kw_map", "r1", T0)
        visit(root, 1, "bank", 3, t=T0 + 1000)
        KWR.claim_quest(root, econ, 1, "kw_q_bank3", "r2", T0 + 5000)
        rep = KWR.economy_report(root, 1)
        self.assertEqual(rep["by_kind"], {"item_buy": 1, "quest_reward": 1})
        self.assertEqual(rep["spent"], KWE.ITEM_PRICES["kw_map"])
        self.assertEqual(rep["rewards_napas"], KWR.QUESTS["kw_q_bank3"]["napas"])


if __name__ == "__main__":
    unittest.main()
