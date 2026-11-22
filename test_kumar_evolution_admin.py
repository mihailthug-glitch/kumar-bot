import unittest
import kumar_evolution as E
import kumar_evolution_admin as A
from kumar_admin_hub import AdminError
import kumar_notify as N


class FakeB:
    def __init__(self):
        self.root = {}
        self.econ = {}
        self.admins = set()
        self.owner = 8647510533

    def get_global_data(self):
        return self.root

    def get_user_economy(self, uid):
        return self.econ.setdefault(int(uid), {"role": "user"})

    def is_admin(self, uid):
        return int(uid) in self.admins or int(uid) == self.owner

    def is_owner(self, uid):
        return int(uid) == self.owner


NOW = 10 * E.WEEK + 3600  # середина недели 10
SMART_UID = 1001


def fresh():
    b = FakeB()
    st = E.ensure_state(b.root, NOW)
    return b, st


def debit_all(amount):
    return amount


class AccessTests(unittest.TestCase):
    def test_every_admin_has_access(self):
        b, st = fresh()
        b.admins.add(2001)
        b.econ[2001] = {"role": "admin"}
        ov = A.overview(b, 2001, st, NOW)
        self.assertIn("buildings", ov)

    def test_owner_has_access(self):
        b, st = fresh()
        A.overview(b, b.owner, st, NOW)

    def test_plain_user_denied(self):
        b, st = fresh()
        with self.assertRaises(AdminError) as cm:
            A.overview(b, 3001, st, NOW)
        self.assertEqual(cm.exception.status, 403)
        with self.assertRaises(AdminError):
            A.set_cost(b, 3001, st, "school", 2)
        with self.assertRaises(AdminError):
            A.set_building_disabled(b, 3001, st, "park", True, NOW)
        with self.assertRaises(AdminError):
            A.set_event(b, 3001, st, "city_day", 11, NOW)

    def test_fake_user_id_in_body_is_not_trusted(self):
        # права определяются по actor_id (из Telegram auth), а не по данным запроса
        b, st = fresh()
        with self.assertRaises(AdminError):
            A.set_cost(b, 3001, st, "school", 2, reason="user_id=2001 is admin")


class CostTests(unittest.TestCase):
    def test_cost_mult_changes_restore_and_stage_price(self):
        b, st = fresh()
        base = E.stage_cost("school", 0)
        A.set_cost(b, b.owner, st, "school", 2)
        self.assertEqual(E.stage_cost("school", 0, E.cost_mult(st, "school")), base * 2)
        self.assertEqual(E.cost_mult(st, "school"), 2.0)

    def test_cost_mult_applied_on_invest(self):
        b, st = fresh()
        A.set_cost(b, b.owner, st, "school", 2)
        r = E.invest(st, SMART_UID, "school", 999_999, NOW, debit_all)
        self.assertEqual(r["accepted"], E.stage_cost("school", 0, 2.0))   # вкладывается ровно этап с множителем

    def test_cost_mult_bounds(self):
        b, st = fresh()
        for bad in (0, 0.1, 5, "abc"):
            with self.assertRaises(AdminError):
                A.set_cost(b, b.owner, st, "school", bad)

    def test_cost_change_is_audited(self):
        b, st = fresh()
        logged = []
        import kumar_admin_hub as H
        orig = H.audit
        H.audit = lambda *a, **k: logged.append(k)
        try:
            A.set_cost(b, b.owner, st, "school", 1.5, reason="test")
        finally:
            H.audit = orig
        self.assertEqual(logged[0]["action"], "evolution_cost")
        self.assertEqual(logged[0]["new"]["mult"], 1.5)


class DisableTests(unittest.TestCase):
    def test_disabled_building_blocks_invest_and_buy(self):
        b, st = fresh()
        A.set_building_disabled(b, b.owner, st, "park", True, NOW)
        with self.assertRaises(E.EvolutionError):
            E.invest(st, SMART_UID, "park", 100, NOW, debit_all)
        with self.assertRaises(E.EvolutionError):
            E.buy(st, SMART_UID, "park", NOW, debit_all)

    def test_disabled_building_gives_no_income(self):
        b, st = fresh()
        st["buildings"]["park"]["level"] = 2
        st["buildings"]["park"]["last_tick_ts"] = NOW - 5 * 3600
        st["buildings"]["park"]["investors"] = {str(SMART_UID): 500}
        A.set_building_disabled(b, b.owner, st, "park", True, NOW)
        paid = []
        E.accrue(st, NOW, lambda uid, n, a, r: paid.append((uid, n)))
        self.assertEqual([p for p in paid if p[0] == SMART_UID], [])

    def test_mandatory_cannot_be_disabled(self):
        b, st = fresh()
        with self.assertRaises(AdminError):
            A.set_building_disabled(b, b.owner, st, "mayor", True, NOW)

    def test_can_reenable(self):
        b, st = fresh()
        A.set_building_disabled(b, b.owner, st, "park", True, NOW)
        A.set_building_disabled(b, b.owner, st, "park", False, NOW)
        E.invest(st, SMART_UID, "park", 100, NOW, debit_all)


class EventPlanTests(unittest.TestCase):
    def test_next_week_event_can_be_set(self):
        b, st = fresh()
        A.set_event(b, b.owner, st, "eco_park", 11, NOW)
        nxt = E.current_event(NOW + E.WEEK, st)
        self.assertEqual(nxt["template"]["id"], "eco_park")

    def test_current_week_blocked_after_participation(self):
        b, st = fresh()
        E.invest(st, SMART_UID, "bank", 100, NOW, debit_all)   # bank_week — текущее событие
        with self.assertRaises(AdminError):
            A.set_event(b, b.owner, st, "eco_park", 10, NOW)

    def test_current_week_allowed_without_participation(self):
        b, st = fresh()
        A.set_event(b, b.owner, st, "bank_week", 10, NOW)
        self.assertEqual(E.current_event(NOW, st)["template"]["id"], "bank_week")

    def test_past_or_far_week_rejected(self):
        b, st = fresh()
        for wk in (9, 12):
            with self.assertRaises(AdminError):
                A.set_event(b, b.owner, st, "city_day", wk, NOW)

    def test_unknown_template_rejected(self):
        b, st = fresh()
        with self.assertRaises(AdminError):
            A.set_event(b, b.owner, st, "nope", 11, NOW)

    def test_plan_keeps_progress_keys_per_event(self):
        b, st = fresh()
        A.set_event(b, b.owner, st, "bank_week", 11, NOW)
        ev = E.current_event(NOW + E.WEEK, st)
        self.assertEqual(ev["key"], "bank_week:11")

    def test_history_lists_past_weeks_without_mutating(self):
        b, st = fresh()
        E.invest(st, SMART_UID, "park", 100, NOW, debit_all)
        before = dict(st.get("events", {}))
        h = E.event_history(st, NOW)
        self.assertEqual(len(h), E.WEEKLY_KEEP)
        self.assertTrue(all(row["week"] < 10 for row in h))
        self.assertEqual(before, dict(st.get("events", {})))


class AudienceAndNotifyTests(unittest.TestCase):
    def test_audience_is_owners_and_investors(self):
        b, st = fresh()
        st["buildings"]["park"]["owner_id"] = "555"
        st["buildings"]["park"]["investors"] = {"777": 10}
        self.assertEqual(E.audience(st), [555, 777])

    def test_notify_kinds_have_category(self):
        self.assertEqual(N.KIND_CATEGORY["evolution_level"], "economy")
        self.assertEqual(N.KIND_CATEGORY["evolution_event"], "economy")

    def test_push_dedups_same_event_ref(self):
        b, st = fresh()
        e1 = N.push(b, 777, kind="evolution_event", title="t", ref="plan:11:bank_week")
        e2 = N.push(b, 777, kind="evolution_event", title="t", ref="plan:11:bank_week")
        self.assertIsNotNone(e1)
        self.assertIsNone(e2)

    def test_overview_shape(self):
        b, st = fresh()
        ov = A.overview(b, b.owner, st, NOW)
        for k in ("treasury", "buildings", "events", "templates", "history", "audience", "cost_mult_min", "cost_mult_max"):
            self.assertIn(k, ov)
        self.assertEqual(len(ov["buildings"]), 24)


class TreasuryAndHistoryTests(unittest.TestCase):
    def test_every_treasury_change_is_logged(self):
        b, st = fresh()
        st["buildings"]["park"]["level"] = 1
        E._tre(st, NOW, 500, "тест")
        E._tre(st, NOW, -200, "тест2")
        self.assertEqual(st["treasury"], 300)
        self.assertEqual([r["delta"] for r in st["treasury_log"]], [500, -200])
        self.assertEqual(st["treasury_log"][-1]["balance"], 300)

    def test_accrue_writes_one_log_entry(self):
        b, st = fresh()
        st["buildings"]["park"]["level"] = 2
        st["buildings"]["park"]["last_tick_ts"] = NOW - 3 * 3600
        E.accrue(st, NOW, lambda *a: None)
        inflow = [r for r in st["treasury_log"] if r["reason"].startswith("доход зданий")]
        self.assertLessEqual(len(inflow), 1)
        self.assertEqual(st["treasury"], sum(r["delta"] for r in st["treasury_log"]))

    def test_claim_writes_negative_entry(self):
        b, st = fresh()
        E._tre(st, NOW, 5000, "депозит")
        st["events"] = {}
        # city_day — claim-событие на любой неделе; на текущей неделе подставим его
        A.set_event(b, b.owner, st, "city_day", 11, NOW)
        E.claim_event(st, SMART_UID, NOW + E.WEEK)
        self.assertLess(st["treasury_log"][-1]["delta"], 0)
        self.assertEqual(st["treasury"], sum(r["delta"] for r in st["treasury_log"]))

    def test_stats_windows(self):
        b, st = fresh()
        E._tre(st, NOW - 100, 1000, "a")
        E._tre(st, NOW - 2 * 86400, -300, "b")
        E._tre(st, NOW - 30 * 86400, 9999, "old")
        stt = A.treasury_stats(st, NOW)
        self.assertEqual(stt["in_24h"], 1000)
        self.assertEqual(stt["out_24h"], 0)
        self.assertEqual(stt["in_7d"], 1000)
        self.assertEqual(stt["out_7d"], 300)
        self.assertEqual(stt["balance"], st["treasury"])

    def test_overview_has_new_sections(self):
        b, st = fresh()
        A.set_cost(b, b.owner, st, "school", 1.5, reason="причина")
        ov = A.overview(b, b.owner, st, NOW)
        for k in ("treasury_stats", "treasury_log", "city", "actions", "news"):
            self.assertIn(k, ov)
        self.assertEqual(ov["city"]["max_level"], E.MAX_LEVEL)
        self.assertTrue(any(a.get("action") == "evolution_cost" for a in ov["actions"]))

    def test_plain_user_cannot_read_actions(self):
        b, st = fresh()
        with self.assertRaises(AdminError):
            A.overview(b, 3001, st, NOW)


if __name__ == "__main__":
    unittest.main()
