import unittest

import kumar_evolution as E
import kumar_city_life as CL
import kumar_fire as FR
import kumar_fair as FA
from kumar_tx import TxError

NOW = 40 * CL.DAY + 1000.0


def fresh(level=0):
    st = E.ensure_state({}, NOW)
    for b in st["buildings"].values():
        b["level"] = level
    st["buildings"]["park"]["investors"] = {"777": 10}
    st["buildings"]["school"]["owner_id"] = "888"
    return st


def name_of(uid):
    return f"player{uid}"


def ok_debit(amount):
    return amount


def broke_debit(amount):
    raise TxError("Не хватает напасов")


def start_fire(st):
    calls = []

    def notify(uids, title, text, ref):
        calls.append((list(uids), title, ref))

    for d in range(1, 400):
        t = d * FR.DAY + 10
        FR.tick(st, t, notify)
        if FR._fires(st)["active"]:
            return t, calls
    raise AssertionError("пожар не начался за 400 дней")


class FireTests(unittest.TestCase):
    def test_fire_starts_on_built_building_and_notifies_audience(self):
        st = fresh(level=1)
        t, calls = start_fire(st)
        active = FR._fires(st)["active"]
        self.assertEqual(st["buildings"][active["bid"]]["level"], 1)
        uids, title, _ = calls[0]
        self.assertIn(777, uids)
        self.assertIn(888, uids)
        self.assertTrue(title)

    def test_no_fire_on_ruins(self):
        st = fresh(level=0)
        for d in range(1, 60):
            FR.tick(st, d * FR.DAY + 10, lambda *a: None)
        self.assertIsNone(FR._fires(st)["active"])

    def test_rescue_min_amount_and_no_fire_errors(self):
        st = fresh(level=1)
        with self.assertRaises(FR.FireError):
            FR.rescue(st, 777, 10, NOW, ok_debit, "a")
        t, _ = start_fire(st)
        with self.assertRaises(FR.FireError):
            FR.rescue(st, 777, FR.RESCUE_MIN - 1, t, ok_debit, "b")

    def test_rescue_debits_only_accepted_and_keeps_treasury(self):
        st = fresh(level=1)
        t, _ = start_fire(st)
        treasury = st["treasury"]
        charged = []

        def debit(amount):
            charged.append(amount)
            return amount
        r = FR.rescue(st, 777, 500, t, debit, "r1")
        self.assertEqual(charged, [r["accepted"]])
        self.assertEqual(FR._fires(st)["active"]["progress"], r["accepted"])
        self.assertEqual(st["treasury"], treasury)

    def test_rescuers_per_hour_limit(self):
        st = fresh(level=1)
        t, _ = start_fire(st)
        for uid in (1, 2, 3):
            FR.rescue(st, uid, 100, t, ok_debit, f"r{uid}")
        with self.assertRaises(FR.FireError):
            FR.rescue(st, 4, 100, t, ok_debit, "r4")
        FR.rescue(st, 2, 100, t, ok_debit, "r2b")               # тот же игрок в тот же час — можно
        FR.rescue(st, 4, 100, t + FR.HOUR, ok_debit, "r4b")     # новый час — новый слот

    def test_extinguish_gives_badges(self):
        st = fresh(level=1)
        t, _ = start_fire(st)
        users = [1, 2, 3]
        i = 0
        while FR._fires(st)["active"] and i < 300:
            FR.rescue(st, users[i % 3], 500, t, ok_debit, f"x{i}")
            i += 1
        self.assertIsNone(FR._fires(st)["active"])
        self.assertEqual(FR._fires(st)["history"][-1]["result"], "out")
        for uid in users:
            self.assertTrue(FR.view(st, t, uid)["badge"])
        self.assertFalse(FR.view(st, t, 999)["badge"])

    def test_fire_burns_out_by_deadline(self):
        st = fresh(level=1)
        t, _ = start_fire(st)
        FR.tick(st, t + FR.FIRE_HOURS * FR.HOUR + 1, lambda *a: None)
        self.assertIsNone(FR._fires(st)["active"])
        self.assertEqual(FR._fires(st)["history"][-1]["result"], "burned")

    def test_view_shape(self):
        st = fresh(level=1)
        t, _ = start_fire(st)
        v = FR.view(st, t, 777)
        self.assertIsNotNone(v["active"])
        self.assertTrue(v["can_rescue"])
        self.assertEqual(v["rescuers_left"], FR.RESCUERS_PER_HOUR)


class FairTests(unittest.TestCase):
    def setUp(self):
        self.st = fresh()
        self.week = FA.week_of(NOW)
        self.items = [i["id"] for i in FA.showcase(self.week)]

    def test_showcase_is_deterministic_and_distinct(self):
        self.assertEqual(len(set(self.items)), FA.FAIR_PER_WEEK)
        self.assertEqual(self.items, [i["id"] for i in FA.showcase(self.week)])

    def test_base_price_without_last_week_sales(self):
        item = self.items[0]
        self.assertEqual(FA.price(self.st, item, self.week), FA._BY_ID[item]["base"])

    def test_price_rises_with_last_week_demand_only(self):
        item = self.items[0]
        base = FA._BY_ID[item]["base"]
        self.st["fair"] = {"owned": {}, "sales": {str(self.week - 1): {item: 4},
                                                  str(self.week): {item: 50}}}
        self.assertEqual(FA.price(self.st, item, self.week), round(base * 1.2))

    def test_demand_is_capped(self):
        item = self.items[0]
        base = FA._BY_ID[item]["base"]
        self.st["fair"] = {"owned": {}, "sales": {str(self.week - 1): {item: 500}}}
        self.assertEqual(FA.price(self.st, item, self.week), base * 2)

    def test_buy_debits_price_and_credits_treasury(self):
        item = self.items[0]
        price = FA.price(self.st, item, self.week)
        treasury = self.st["treasury"]
        charged = []

        def debit(amount):
            charged.append(amount)
            return amount
        r = FA.buy(self.st, 777, item, NOW, debit)
        self.assertEqual(charged, [price])
        self.assertEqual(r["price"], price)
        self.assertEqual(self.st["treasury"], treasury + price)
        self.assertIn(item, FA.view(self.st, NOW, 777)["owned"])

    def test_one_purchase_per_item(self):
        item = self.items[0]
        FA.buy(self.st, 777, item, NOW, ok_debit)
        with self.assertRaises(FA.FairError):
            FA.buy(self.st, 777, item, NOW, ok_debit)

    def test_only_showcase_items(self):
        off = next(i["id"] for i in FA.ITEMS if i["id"] not in self.items)
        with self.assertRaises(FA.FairError):
            FA.buy(self.st, 777, off, NOW, ok_debit)

    def test_insufficient_funds_changes_nothing(self):
        item = self.items[0]
        treasury = self.st["treasury"]
        with self.assertRaises(TxError):
            FA.buy(self.st, 777, item, NOW, broke_debit)
        self.assertEqual(FA.view(self.st, NOW, 777)["owned"], [])
        self.assertEqual(self.st["treasury"], treasury)
        self.assertEqual(self.st.get("fair", {}).get("sales", {}), {})


class LegendTests(unittest.TestCase):
    def test_level_legends_queue_and_post_one_per_day(self):
        st = fresh()
        CL.world_tick(st, NOW)
        for bid in E.MANDATORY:
            st["buildings"][bid]["level"] = 2
        same_day = CL.world_tick(st, NOW)
        self.assertFalse(any("Легенда" in n for n in same_day))
        d1 = CL.world_tick(st, NOW + CL.DAY)
        self.assertEqual(sum("Легенда" in n for n in d1), 1)
        self.assertEqual(CL.world_tick(st, NOW + CL.DAY + 5), [])
        d2 = CL.world_tick(st, NOW + 2 * CL.DAY)
        self.assertEqual(sum("Легенда" in n for n in d2), 1)

    def test_legend_chain_not_repeated_for_same_level(self):
        st = fresh()
        CL.world_tick(st, NOW)
        for bid in E.MANDATORY:
            st["buildings"][bid]["level"] = 2
        CL.world_tick(st, NOW)
        for bid in E.MANDATORY:
            st["buildings"][bid]["level"] = 1
        CL.world_tick(st, NOW)
        for bid in E.MANDATORY:
            st["buildings"][bid]["level"] = 2
        CL.world_tick(st, NOW)
        self.assertEqual(len(st["life"]["legend_queue"]), len(CL.LEGENDS[2]))


class SecretTests(unittest.TestCase):
    def test_unlock_by_personal_investment(self):
        st = fresh()
        self.assertFalse(CL.secret_view(st, 777)["unlocked"])
        st["buildings"]["park"]["investors"]["777"] = CL.SECRET_STEPS[0][0]
        self.assertTrue(CL.secret_view(st, 777)["steps"][0]["done"])
        st["buildings"]["park"]["investors"]["777"] = CL.SECRET_STEPS[-1][0]
        v = CL.secret_view(st, 777)
        self.assertTrue(v["unlocked"])
        self.assertEqual(v["building"]["title"], CL.SECRET_BUILDING["title"])
        self.assertIsNone(CL.secret_view(st, 1)["building"])


class RecordsTests(unittest.TestCase):
    def test_best_inflow_and_calm_streak(self):
        st = fresh()
        day = CL.DAY
        st["treasury_log"] = [
            {"ts": 0 * day + 1, "delta": 100, "balance": 100, "reason": ""},
            {"ts": 1 * day + 1, "delta": -5, "balance": 95, "reason": ""},
            {"ts": 2 * day + 1, "delta": 50, "balance": 145, "reason": ""},
            {"ts": 3 * day + 1, "delta": 10, "balance": 155, "reason": ""},
            {"ts": 4 * day + 1, "delta": -1, "balance": 154, "reason": ""},
        ]
        r = CL.records_view(st)
        self.assertEqual(r["best_inflow"], {"day": 0, "amount": 100})
        self.assertEqual(r["calm_streak_days"], 2)

    def test_empty_log(self):
        r = CL.records_view(fresh())
        self.assertIsNone(r["best_inflow"])
        self.assertEqual(r["calm_streak_days"], 0)

    def test_view_contains_stage3_blocks(self):
        v = CL.view(fresh(level=1), NOW, 777, name_of)
        for key in ("fire", "fair", "secret", "records"):
            self.assertIn(key, v)


if __name__ == "__main__":
    unittest.main()
