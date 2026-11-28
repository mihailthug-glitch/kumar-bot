import asyncio
import unittest

from kumar_storage import Storage


class Fake:
    def __init__(self, fail_get=False, fail_set=False):
        self.data = {}
        self.fail_get = fail_get
        self.fail_set = fail_set
        self.sets = 0

    async def get(self, key):
        if self.fail_get:
            raise RuntimeError("down")
        return self.data.get(key)

    async def set(self, key, raw):
        if self.fail_set:
            raise RuntimeError("down")
        self.sets += 1
        self.data[key] = raw


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def run(c):
    return asyncio.run(c)


class StorageTests(unittest.TestCase):
    def test_load_prefers_primary(self):
        p, m = Fake(), Fake()
        p.data["k"] = "P"; m.data["k"] = "M"
        st = Storage(primary=p, mirror=m)
        self.assertEqual(run(st.load("k")), ("P", "primary"))

    def test_load_falls_back_to_mirror_when_primary_empty(self):
        # миграция: первый запуск с пустым Postgres берёт данные из Upstash
        p, m = Fake(), Fake()
        m.data["k"] = "M"
        st = Storage(primary=p, mirror=m)
        self.assertEqual(run(st.load("k")), ("M", "mirror"))

    def test_primary_error_refuses_to_start_empty(self):
        # основная база не ответила: зеркало не используем, помечаем чтение недоверенным
        p, m = Fake(fail_get=True), Fake()
        m.data["k"] = "M"
        st = Storage(primary=p, mirror=m)
        self.assertEqual(run(st.load("k")), (None, None))
        self.assertFalse(st.read_ok)

    def test_mirror_error_on_empty_primary_is_untrusted(self):
        # Neon пуст, Upstash не ответил: не знаем, есть ли данные для миграции
        st = Storage(primary=Fake(), mirror=Fake(fail_get=True))
        self.assertEqual(run(st.load("k")), (None, None))
        self.assertFalse(st.read_ok)

    def test_fresh_install_is_trusted(self):
        st = Storage(primary=Fake(), mirror=Fake())
        run(st.load("k"))
        self.assertTrue(st.read_ok)

    def test_primary_data_is_trusted(self):
        p = Fake(); p.data["k"] = "P"
        st = Storage(primary=p, mirror=Fake(fail_get=True))
        self.assertEqual(run(st.load("k")), ("P", "primary"))
        self.assertTrue(st.read_ok)

    def test_load_nothing(self):
        st = Storage(primary=Fake(), mirror=Fake())
        self.assertEqual(run(st.load("k")), (None, None))
        self.assertTrue(st.read_ok)

    def test_mirror_is_throttled(self):
        clock = Clock()
        p, m = Fake(), Fake()
        st = Storage(primary=p, mirror=m, mirror_interval=300, clock=clock)
        for i in range(50):
            run(st.save("k", f"v{i}"))
        self.assertEqual(p.sets, 50)   # основная база пишется каждый раз
        self.assertEqual(m.sets, 1)    # зеркало — один раз

    def test_mirror_updates_after_interval_and_on_force(self):
        clock = Clock()
        p, m = Fake(), Fake()
        st = Storage(primary=p, mirror=m, mirror_interval=300, clock=clock)
        run(st.save("k", "a"))
        clock.t = 301
        run(st.save("k", "b"))
        self.assertEqual(m.data["k"], "b")
        clock.t = 302
        run(st.save("k", "c", force=True))
        self.assertEqual(m.data["k"], "c")

    def test_primary_down_writes_mirror_immediately(self):
        clock = Clock()
        p, m = Fake(fail_set=True), Fake()
        st = Storage(primary=p, mirror=m, mirror_interval=300, clock=clock)
        self.assertFalse(run(st.save("k", "a")))
        self.assertEqual(m.data["k"], "a")  # mirror got a recovery copy, but primary commit failed

    def test_no_primary_behaves_like_old_upstash_only(self):
        m = Fake()
        st = Storage(primary=None, mirror=m, mirror_interval=300)
        run(st.save("k", "a"))
        run(st.save("k", "b"))
        self.assertEqual(m.sets, 2)

    def test_both_down_reports_failure(self):
        st = Storage(primary=Fake(fail_set=True), mirror=Fake(fail_set=True))
        self.assertFalse(run(st.save("k", "a")))


if __name__ == "__main__":
    unittest.main()
