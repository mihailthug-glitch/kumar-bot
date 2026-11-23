import asyncio
import unittest

import kumar_webapp as W


class SlowB:
    """Имитирует медленное сохранение (сеть + fsync)."""
    def __init__(self, delay=0.15):
        self.delay = delay
        self.calls = 0
        self.persisted = []

    async def save_memory_to_storage(self, reason=None):
        self.calls += 1
        snap = len(self.persisted)
        await asyncio.sleep(self.delay)
        self.persisted.append(snap)


class DebounceTests(unittest.TestCase):
    def setUp(self):
        self._old = W.SAVE_DEBOUNCE
        W.SAVE_DEBOUNCE = 0.02
        W._SAVE.update({"task": None, "dirty": False, "reason": None})

    def tearDown(self):
        W.SAVE_DEBOUNCE = self._old

    def make_api(self, B):
        api = object.__new__(W.KumarWebApi)
        api.B = B
        return api

    def test_save_returns_immediately_without_waiting_for_storage(self):
        async def run():
            B = SlowB(delay=0.5)
            api = self.make_api(B)
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            await api._save()
            elapsed = loop.time() - t0
            await asyncio.sleep(0.6)     # дождаться фонового сохранения
            return elapsed, B
        elapsed, B = asyncio.run(run())
        self.assertLess(elapsed, 0.1)    # ответ не ждёт медленного сохранения
        self.assertEqual(B.calls, 1)

    def test_many_changes_coalesce_into_one_save(self):
        async def run():
            B = SlowB(delay=0.01)
            api = self.make_api(B)
            for _ in range(20):
                await api._save()
            await asyncio.sleep(0.2)
            return B
        B = asyncio.run(run())
        self.assertLessEqual(B.calls, 2)

    def test_change_during_running_save_is_not_lost(self):
        async def run():
            B = SlowB(delay=0.2)
            api = self.make_api(B)
            await api._save()
            await asyncio.sleep(0.05)     # первое сохранение уже идёт
            await api._save()             # новое изменение во время сохранения
            await asyncio.sleep(0.6)
            return B
        B = asyncio.run(run())
        self.assertEqual(B.calls, 2)      # второе сохранение не потерялось

    def test_storage_error_does_not_break_later_saves(self):
        class Flaky(SlowB):
            async def save_memory_to_storage(self, reason=None):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("boom")
        async def run():
            B = Flaky(delay=0)
            api = self.make_api(B)
            await api._save()
            await asyncio.sleep(0.1)
            await api._save()
            await asyncio.sleep(0.1)
            return B
        B = asyncio.run(run())
        self.assertEqual(B.calls, 2)


if __name__ == "__main__":
    unittest.main()
