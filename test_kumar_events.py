"""Kumar Evolution, этап 7a: события (награды из казны), недельный рейтинг, достижения."""
import unittest

import kumar_evolution as E

NOW = 10 * E.WEEK + 1000.0        # середина недели
WEEK_NO = 10


class Wallet:
    def __init__(self, balance):
        self.balance = balance

    def debit(self, amount):
        if amount > self.balance:
            raise ValueError("нет денег")
        self.balance -= amount
        return amount


def event_index_for(week):
    return week % len(E.EVENT_TEMPLATES)


class EventRotationTests(unittest.TestCase):
    def test_one_event_per_week_by_rotation(self):
        ev = E.current_event(NOW)
        self.assertEqual(ev["template"]["id"], E.EVENT_TEMPLATES[event_index_for(WEEK_NO)]["id"])
        self.assertEqual(ev["end"] - ev["start"], E.WEEK)

    def test_event_changes_next_week(self):
        a = E.current_event(NOW)["key"]
        b = E.current_event(NOW + E.WEEK)["key"]
        self.assertNotEqual(a, b)


class TreasuryRewardTests(unittest.TestCase):
    def setUp(self):
        self.st = E.ensure_state({}, NOW)
        self.st["treasury"] = 10_000

    def _force_event(self, template_id):
        idx = next(i for i, t in enumerate(E.EVENT_TEMPLATES) if t["id"] == template_id)
        self.week_shift = (idx - WEEK_NO) % len(E.EVENT_TEMPLATES)
        return NOW + self.week_shift * E.WEEK

    def test_claim_event_pays_from_treasury_and_is_one_time(self):
        now = self._force_event("city_day")
        pay = E.claim_event(self.st, 1, now)
        self.assertEqual(pay, 300)                       # уровень 0: 300 + 30*0
        self.assertEqual(self.st["treasury"], 10_000 - pay)
        with self.assertRaises(E.EvolutionError):
            E.claim_event(self.st, 1, now)               # повторно нельзя

    def test_reward_is_capped_by_treasury_and_never_negative(self):
        now = self._force_event("city_day")
        self.st["treasury"] = 100
        self.assertEqual(E.claim_event(self.st, 1, now), 100)
        self.assertEqual(self.st["treasury"], 0)
        with self.assertRaises(E.EvolutionError):
            E.claim_event(self.st, 2, now)                # казна пуста

    def test_quest_needs_progress_before_claim(self):
        now = self._force_event("road_repair")
        with self.assertRaises(E.EvolutionError):
            E.claim_event(self.st, 1, now)
        E.invest(self.st, 1, "house", 1000, now, Wallet(10**6).debit)
        self.assertEqual(E.claim_event(self.st, 1, now), 400)

    def test_building_specific_quest_ignores_other_buildings(self):
        now = self._force_event("bank_week")
        E.invest(self.st, 1, "house", 2000, now, Wallet(10**6).debit)
        view = E.event_view(self.st, 1, now)
        self.assertEqual(view["progress"], 0)
        E.invest(self.st, 1, "bank", 2000, now, Wallet(10**6).debit)
        self.assertTrue(E.event_view(self.st, 1, now)["claimable"])

    def test_events_do_not_mint_napas(self):
        now = self._force_event("city_day")
        before = self.st["treasury"]
        pay = E.claim_event(self.st, 1, now)
        self.assertEqual(self.st["treasury"] + pay, before)


class WeeklyTests(unittest.TestCase):
    def test_weekly_top_counts_only_current_week(self):
        st = E.ensure_state({}, NOW)
        E.invest(st, 1, "house", 500, NOW, Wallet(10**6).debit)
        E.invest(st, 2, "house", 900, NOW, Wallet(10**6).debit)
        top = E.weekly_top(st, NOW)
        self.assertEqual(top[0]["id"], "2")
        self.assertEqual(E.weekly_top(st, NOW + E.WEEK), [])     # на следующей неделе пусто

    def test_old_weeks_are_pruned(self):
        st = E.ensure_state({}, NOW)
        for w in range(10):
            E.invest(st, 1, "house", 10, NOW + w * E.WEEK, Wallet(10**6).debit)
        self.assertLessEqual(len(st["weekly"]), E.WEEKLY_KEEP + 1)


class AchievementTests(unittest.TestCase):
    def setUp(self):
        self.st = E.ensure_state({}, NOW)

    def done(self, uid, aid):
        return next(a["done"] for a in E.achievements(self.st, uid) if a["id"] == aid)

    def test_first_invest_and_first_restored(self):
        self.assertFalse(self.done(1, "first_invest"))
        E.invest(self.st, 1, "bakery", E.stage_cost("bakery", 0), NOW, Wallet(10**6).debit)
        self.assertTrue(self.done(1, "first_invest"))
        self.assertTrue(self.done(1, "first_restored"))

    def test_school_and_hospital_helpers(self):
        E.invest(self.st, 1, "school", 100, NOW, Wallet(10**6).debit)
        self.assertTrue(self.done(1, "school_helper"))
        self.assertFalse(self.done(1, "hospital_helper"))

    def test_invest_in_ten_buildings(self):
        names = list(E.CATALOG)[:10]
        for bid in names:
            E.invest(self.st, 1, bid, 10, NOW, Wallet(10**6).debit)
        self.assertTrue(self.done(1, "invest_10"))

    def test_owner_and_biggest_investor(self):
        E.invest(self.st, 1, "house", 900, NOW, Wallet(10**6).debit)
        E.invest(self.st, 2, "house", 100, NOW, Wallet(10**6).debit)
        self.assertTrue(self.done(1, "biggest_investor"))
        self.assertFalse(self.done(2, "biggest_investor"))
        self.st["buildings"]["hotel"]["level"] = 1
        E.buy(self.st, 2, "hotel", NOW, Wallet(10**7).debit)
        self.assertTrue(self.done(2, "first_owner"))

    def test_city_achievements_need_investment_and_city_level(self):
        for bid in E.MANDATORY:
            self.st["buildings"][bid]["level"] = 5
        self.assertFalse(self.done(1, "city_5"))           # не вкладывался
        E.invest(self.st, 1, "house", 10, NOW, Wallet(10**6).debit)
        self.assertTrue(self.done(1, "city_5"))
        self.assertFalse(self.done(1, "city_10"))

    def test_achievement_list_is_complete(self):
        self.assertEqual(len(E.achievements(self.st, 1)), len(E.ACHIEVEMENTS))


if __name__ == "__main__":
    unittest.main()
