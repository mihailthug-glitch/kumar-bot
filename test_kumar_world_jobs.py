"""Kumar World: профессии. Чистая логика, без aiogram и сети."""
import unittest

import kumar_world as KW
import kumar_world_jobs as J

PLACES = {"park": {"level": 2}, "bank": {"level": 3}, "post": {"level": 2},
          "factory": {"level": 2}, "station": {"level": 2}, "parking": {"level": 2},
          "supermarket": {"level": 2}, "business_center": {"level": 2}, "school": {"level": 1}}
T0 = 1_000_000.0


def setup():
    root = {}
    KW.ensure_char(root, 1, PLACES, now=T0)
    econ = {"balance": 0}
    return root, econ


def add_visits(root, uid, place, n):
    v = KW._root(root)["visits"].setdefault(KW._key(uid), {}).setdefault(place, {"n": 0, "last": 0.0})
    v["n"] += n


def first_task(root, uid, now):
    return J.issue_tasks(root, uid, now)[0]


class IssueTests(unittest.TestCase):
    def test_server_issues_active_limit_tasks(self):
        root, _ = setup()
        tasks = J.issue_tasks(root, 1, T0)
        self.assertEqual(len(tasks), J.ACTIVE_LIMIT)
        self.assertEqual(len({t["id"] for t in tasks}), J.ACTIVE_LIMIT)

    def test_tasks_are_deterministic_for_same_day(self):
        a, _ = setup()
        b, _ = setup()
        self.assertEqual([t["id"] for t in J.issue_tasks(a, 1, T0)],
                         [t["id"] for t in J.issue_tasks(b, 1, T0)])

    def test_reward_depends_on_difficulty(self):
        root, _ = setup()
        for t in J.issue_tasks(root, 1, T0):
            self.assertEqual(t["reward"], J.REWARD[t["diff"]])


class ClaimTests(unittest.TestCase):
    def test_claim_rejected_until_visits_done(self):
        root, econ = setup()
        t = first_task(root, 1, T0)
        with self.assertRaisesRegex(J.JobError, "не выполнено"):
            J.claim(root, econ, 1, t["id"], "c-1", T0 + 1000)
        self.assertEqual(econ["balance"], 0)

    def test_completed_task_pays_after_minimum_time(self):
        root, econ = setup()
        t = first_task(root, 1, T0)
        add_visits(root, 1, t["place"], t["need"])
        with self.assertRaisesRegex(J.JobError, "Слишком быстро"):
            J.claim(root, econ, 1, t["id"], "c-2", T0 + 1)
        r = J.claim(root, econ, 1, t["id"], "c-3", T0 + J.MIN_SECONDS[t["diff"]] + 1)
        self.assertEqual(r["paid"], t["reward"])
        self.assertEqual(econ["balance"], t["reward"])

    def test_same_task_cannot_be_paid_twice(self):
        root, econ = setup()
        t = first_task(root, 1, T0)
        add_visits(root, 1, t["place"], t["need"])
        now = T0 + 10_000
        J.claim(root, econ, 1, t["id"], "c-4", now)
        with self.assertRaisesRegex(J.JobError, "нет или оно уже закрыто"):
            J.claim(root, econ, 1, t["id"], "c-5", now + 1000)
        self.assertEqual(econ["balance"], t["reward"])

    def test_repeated_transaction_is_idempotent(self):
        root, econ = setup()
        t = first_task(root, 1, T0)
        add_visits(root, 1, t["place"], t["need"])
        now = T0 + 10_000
        J.claim(root, econ, 1, t["id"], "same", now)
        self.assertEqual(J.claim(root, econ, 1, t["id"], "same", now), {"duplicate": True})
        self.assertEqual(econ["balance"], t["reward"])

    def test_cooldown_between_payouts(self):
        root, econ = setup()
        tasks = J.issue_tasks(root, 1, T0)
        for t in tasks[:2]:
            add_visits(root, 1, t["place"], t["need"])
        now = T0 + 10_000
        J.claim(root, econ, 1, tasks[0]["id"], "k1", now)
        with self.assertRaisesRegex(J.JobError, "Подожди"):
            J.claim(root, econ, 1, tasks[1]["id"], "k2", now + 1)

    def test_expired_task_rejected(self):
        root, econ = setup()
        t = first_task(root, 1, T0)
        add_visits(root, 1, t["place"], t["need"])
        with self.assertRaisesRegex(J.JobError, "истекло"):
            J.claim(root, econ, 1, t["id"], "e1", T0 + J.TASK_TTL + 10)


class DailyCapTests(unittest.TestCase):
    def test_daily_cap_is_reached_exactly_and_never_exceeded_within_one_utc_day(self):
        root, econ = setup()
        day_start = (int(T0 // 86400)) * 86400 + 3600   # внутри одних UTC-суток
        tt = day_start
        paid_total = 0
        for _ in range(200):  # выполняем задания, пока есть что выполнять в этот день
            open_tasks = J.issue_tasks(root, 1, tt)
            if not open_tasks:
                break
            for t in open_tasks:
                add_visits(root, 1, t["place"], t["need"])
            progressed = False
            for t in open_tasks:
                tt += J.MIN_SECONDS[3] + J.CLAIM_COOLDOWN   # достаточно времени на любое задание
                try:
                    r = J.claim(root, econ, 1, t["id"], f"cap-{t['id']}-{tt}", tt)
                    paid_total += r["paid"]
                    progressed = True
                except J.JobError:
                    pass
            if not progressed:
                break
        self.assertEqual(paid_total, J.DAILY_CAP)
        self.assertEqual(econ["balance"], J.DAILY_CAP)
        with self.assertRaisesRegex(J.JobError, "лимит"):
            t = J.issue_tasks(root, 1, tt)[0]
            add_visits(root, 1, t["place"], t["need"])
            J.claim(root, econ, 1, t["id"], "over", tt + 10_000)

    def test_cap_resets_next_utc_day(self):
        root, econ = setup()
        j = J._jobs(root, 1)
        j["day"] = int(T0 // 86400)
        j["paid"] = J.DAILY_CAP
        self.assertEqual(J.view(root, 1, T0)["paid_today"], J.DAILY_CAP)
        self.assertEqual(J.view(root, 1, T0 + 86400)["paid_today"], 0)

    def test_job_cap_is_independent_of_daily_reward(self):
        import kumar_economy as KE
        self.assertNotEqual(J.DAILY_CAP, KE.DAILY_REWARD_CAP)
        self.assertEqual(J.DAILY_CAP, 5000)


class ViewTests(unittest.TestCase):
    def test_view_marks_ready_tasks(self):
        root, econ = setup()
        t = first_task(root, 1, T0)
        add_visits(root, 1, t["place"], t["need"])
        ready = [x for x in J.view(root, 1, T0)["tasks"] if x["id"] == t["id"]][0]
        self.assertTrue(ready["ready"])


if __name__ == "__main__":
    unittest.main()
