import unittest

import kumar_evolution as E
import kumar_city_life as CL

NOW = 40 * CL.DAY + 1000.0


def fresh():
    root = {}
    st = E.ensure_state(root, NOW)
    st["buildings"]["park"]["investors"] = {"777": 10}
    st["buildings"]["school"]["owner_id"] = "888"
    return st


def name_of(uid):
    return f"player{uid}"


class VotingTests(unittest.TestCase):
    def test_options_are_deterministic_and_three_kinds(self):
        st = fresh()
        a = CL.vote_options(st, 5)
        self.assertEqual(a, CL.vote_options(st, 5))
        kinds = {o["id"].split(":")[0] for o in a}
        self.assertTrue({"e", "l"} <= kinds)
        self.assertLessEqual(len(a), 3)

    def test_only_participants_can_vote(self):
        st = fresh()
        opt = CL.vote_options(st, CL.period(NOW))[0]["id"]
        with self.assertRaises(CL.LifeError):
            CL.cast_vote(st, 1234, opt, NOW)
        CL.cast_vote(st, 777, opt, NOW)                    # инвестор может

    def test_invalid_option_rejected(self):
        st = fresh()
        with self.assertRaises(CL.LifeError):
            CL.cast_vote(st, 777, "b:nonexistent", NOW)

    def test_one_vote_per_period_can_change(self):
        st = fresh()
        opts = CL.vote_options(st, CL.period(NOW))
        CL.cast_vote(st, 777, opts[0]["id"], NOW)
        CL.cast_vote(st, 777, opts[-1]["id"], NOW)
        v = CL.view(st, NOW, 777, name_of)
        self.assertEqual(v["vote"]["my"], opts[-1]["id"])
        self.assertEqual(sum(o["votes"] for o in v["vote"]["options"]), 1)

    def test_resolve_applies_lamp_and_records_result(self):
        st = fresh()
        p = CL.period(NOW)
        lamp_opt = next(o["id"] for o in CL.vote_options(st, p) if o["id"].startswith("l:"))
        CL.cast_vote(st, 777, lamp_opt, NOW)
        later = (p + 1) * CL.VOTE_PERIOD + 10
        news = CL.resolve(st, later)
        self.assertEqual(len(news), 1)
        self.assertEqual(st["life"]["lamp"], lamp_opt.split(":")[1])
        self.assertEqual(st["life"]["results"][-1]["votes"], 1)
        self.assertNotIn(str(p), st["life"]["votes"])     # голоса закрытого периода убраны

    def test_tie_goes_to_first_option(self):
        st = fresh()
        p = CL.period(NOW)
        opts = CL.vote_options(st, p)
        CL.cast_vote(st, 777, opts[0]["id"], NOW)
        CL.cast_vote(st, 888, opts[1]["id"], NOW)
        CL.resolve(st, (p + 1) * CL.VOTE_PERIOD + 1)
        self.assertEqual(st["life"]["results"][-1]["title"], opts[0]["title"])

    def test_featured_building_option(self):
        st = fresh()
        p = CL.period(NOW)
        b_opt = next((o["id"] for o in CL.vote_options(st, p) if o["id"].startswith("b:")), None)
        if b_opt is None:
            self.skipTest("нет улучшаемых зданий")
        CL.cast_vote(st, 777, b_opt, NOW)
        CL.resolve(st, (p + 1) * CL.VOTE_PERIOD + 1)
        self.assertEqual(st["life"]["featured"], b_opt.split(":")[1])

    def test_event_option_sets_next_week_plan(self):
        st = fresh()
        p = CL.period(NOW)
        e_opt = next(o["id"] for o in CL.vote_options(st, p) if o["id"].startswith("e:"))
        CL.cast_vote(st, 777, e_opt, NOW)
        closed = (p + 1) * CL.VOTE_PERIOD + 1
        CL.resolve(st, closed)
        week_next = int(closed // E.WEEK) + 1     # решение действует на неделю после закрытия голосования
        self.assertEqual(st["event_plan"].get(str(week_next)), e_opt.split(":")[1])

    def test_voting_does_not_touch_economy(self):
        st = fresh()
        t0 = st.get("treasury", 0)
        opts = CL.vote_options(st, CL.period(NOW))
        CL.cast_vote(st, 777, opts[0]["id"], NOW)
        CL.resolve(st, (CL.period(NOW) + 1) * CL.VOTE_PERIOD + 1)
        self.assertEqual(st.get("treasury", 0), t0)


class DailyTests(unittest.TestCase):
    def test_rumor_and_mayor_once_per_day(self):
        st = fresh()
        first = CL.daily(st, NOW, name_of)
        self.assertTrue(any("Слух дня" in t for t in first))
        self.assertTrue(any("Мэр дня" in t for t in first))
        self.assertEqual(CL.daily(st, NOW + 60, name_of), [])   # в тот же день — ничего

    def test_new_day_new_rumor(self):
        st = fresh()
        CL.daily(st, NOW, name_of)
        nxt = CL.daily(st, NOW + CL.DAY, name_of)
        self.assertTrue(any("Слух дня" in t for t in nxt))

    def test_mayor_is_a_participant(self):
        st = fresh()
        for d in range(20):
            m = CL.mayor_of(st, NOW + d * CL.DAY)
            self.assertIn(m, {777, 888})

    def test_no_mayor_without_participants(self):
        st = E.ensure_state({}, NOW)
        for b in st["buildings"].values():
            b["investors"] = {}
            b["owner_id"] = None
        self.assertIsNone(CL.mayor_of(st, NOW))
        self.assertEqual(CL.daily(st, NOW, name_of)[0].startswith("🗞"), True)


class ViewTests(unittest.TestCase):
    def test_view_shape_and_mayor_name(self):
        st = fresh()
        v = CL.view(st, NOW, 777, name_of)
        self.assertEqual(len(v["vote"]["options"]), len(CL.vote_options(st, CL.period(NOW))))
        self.assertTrue(v["vote"]["can_vote"])
        self.assertIsNotNone(v["mayor"])
        self.assertTrue(v["mayor"]["name"].startswith("player"))
        self.assertEqual(v["lamp"]["id"], "gold")

    def test_view_hides_other_votes(self):
        st = fresh()
        opt = CL.vote_options(st, CL.period(NOW))[0]["id"]
        CL.cast_vote(st, 888, opt, NOW)
        v = CL.view(st, NOW, 777, name_of)
        self.assertIsNone(v["vote"]["my"])
        self.assertEqual(v["vote"]["options"][0]["votes"], 1)   # счётчик общий, кто голосовал — нет


if __name__ == "__main__":
    unittest.main()
