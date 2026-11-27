"""РЕАЛЬНЫЕ интеграционные тесты на PostgreSQL (asyncpg, advisory lock).

Запуск: TEST_DATABASE_URL=postgres://... python -m unittest test_instance_lock_pg -v
Без TEST_DATABASE_URL тесты пропускаются. Пропуск — это НЕ прохождение.
Используется отдельный тестовый ключ токена; основная база не трогается."""
import asyncio
import os
import unittest

import kumar_instance_lock as IL

DSN = os.environ.get("TEST_DATABASE_URL", "").strip()
TOKEN_A = "pg-test-token-A-0000000000"
TOKEN_B = "pg-test-token-B-0000000000"


@unittest.skipUnless(DSN, "TEST_DATABASE_URL не задан: реальные PostgreSQL-тесты не запущены")
class RealPostgresLockTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_gets_lock_second_same_token_does_not(self):
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        try:
            self.assertFalse(await l2.try_acquire())
        finally:
            await l1.release()
            await l2.release()

    async def test_second_gets_lock_after_first_releases(self):
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        await l1.release()
        self.assertTrue(await l2.try_acquire())
        await l2.release()

    async def test_abrupt_connection_loss_frees_lock(self):
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        l1._conn.terminate()                     # аварийный обрыв, без unlock
        await asyncio.sleep(0.5)
        try:
            self.assertTrue(await l2.try_acquire())
        finally:
            await l2.release()

    async def test_different_tokens_have_independent_locks(self):
        la = IL.InstanceLock(DSN, TOKEN_A)
        lb = IL.InstanceLock(DSN, TOKEN_B)
        self.assertTrue(await la.try_acquire())
        try:
            self.assertTrue(await lb.try_acquire())
        finally:
            await la.release()
            await lb.release()

    async def test_lock_loss_stops_and_reports(self):
        lost = []

        async def on_lost():
            lost.append(True)
        l1 = IL.InstanceLock(DSN, TOKEN_A, on_lost=on_lost)
        self.assertTrue(await l1.try_acquire())
        l1._conn.terminate()
        await asyncio.sleep(0.5)
        self.assertEqual(lost, [True])
        self.assertFalse(l1.held())


@unittest.skipUnless(DSN, "TEST_DATABASE_URL не задан: реальные тесты эпохи не запущены")
class RealPostgresFencingTests(unittest.IsolatedAsyncioTestCase):
    """РЕАЛЬНАЯ семантика PostgreSQL: токен эпохи, FOR SHARE против UPDATE, конкурентные записи.
    Запускать ТОЛЬКО на тестовой базе или ветке Neon. Таблицы схемы не меняются: используется kumar_kv
    и тестовые ключи с префиксом test_fence_."""

    async def asyncSetUp(self):
        import asyncpg
        import kumar_write_fence as WF
        import kumar_storage as KS
        WF.reset_for_tests()
        self.WF = WF
        self.KS = KS
        self.store = KS.PgKV(DSN)
        self.raw = await asyncpg.connect(DSN, timeout=10)
        await self.raw.execute(IL.CREATE_KV)
        await self.raw.execute("DELETE FROM kumar_kv WHERE key LIKE 'test_fence_%'")

    async def asyncTearDown(self):
        self.WF.reset_for_tests()
        await self.raw.execute("DELETE FROM kumar_kv WHERE key LIKE 'test_fence_%'")
        await self.raw.close()
        await self.store.close()

    @staticmethod
    def _counter(token):
        return int(str(token).split(":")[0])

    async def test_epoch_counter_increases_and_stale_token_is_refused_by_db(self):
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        t1 = self.WF.epoch()
        await l1.release()
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l2.try_acquire())
        t2 = self.WF.epoch()
        try:
            self.assertEqual(self._counter(t2), self._counter(t1) + 1)
            self.assertNotEqual(t1, t2)
            self.WF.enable(t1)                       # старый токен
            with self.assertRaises(self.WF.FencedWrite):
                await self.store.set("test_fence_probe", "stale")
        finally:
            await l2.release()

    async def test_recreating_epoch_row_does_not_reset_counter(self):
        """INSERT ... ON CONFLICT DO NOTHING: существующую строку не перезаписываем."""
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        before = await self.raw.fetchval("SELECT value FROM kumar_kv WHERE key = $1", self.WF.EPOCH_KEY)
        await l1.release()
        await self.raw.execute(
            "INSERT INTO kumar_kv (key, value) VALUES ($1, '0:init') ON CONFLICT (key) DO NOTHING",
            self.WF.EPOCH_KEY)
        after = await self.raw.fetchval("SELECT value FROM kumar_kv WHERE key = $1", self.WF.EPOCH_KEY)
        self.assertEqual(before, after)

    async def test_deleted_epoch_row_still_gives_unique_token(self):
        """Даже если строку удалили и счётчик обнулился, старый токен не совпадёт (nonce)."""
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        old = self.WF.epoch()
        await l1.release()
        await self.raw.execute("DELETE FROM kumar_kv WHERE key = $1", self.WF.EPOCH_KEY)
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l2.try_acquire())
        new = self.WF.epoch()
        try:
            self.assertNotEqual(old, new)
            self.WF.enable(old)
            with self.assertRaises(self.WF.FencedWrite):
                await self.store.set("test_fence_probe", "stale")
        finally:
            await l2.release()

    async def test_claim_waits_for_inflight_write_to_commit(self):
        """Запись старого держит FOR SHARE до фиксации. Захват новой эпохи ждёт её окончания."""
        import asyncpg
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        self.WF.enable(self.WF.epoch())
        holder = await asyncpg.connect(DSN, timeout=10)
        tx = holder.transaction()
        await tx.start()
        await holder.fetchval("SELECT value FROM kumar_kv WHERE key = $1 FOR SHARE", self.WF.EPOCH_KEY)
        await l1.release()
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        claim = asyncio.ensure_future(l2.try_acquire())
        await asyncio.sleep(0.5)
        self.assertFalse(claim.done(), "захват эпохи обязан ждать незавершённую запись")
        await tx.commit()
        await holder.close()
        self.assertTrue(await asyncio.wait_for(claim, 20))
        await l2.release()

    async def test_inflight_write_committed_before_takeover_is_visible_to_new_leader(self):
        """Запись старого, зафиксированная ДО захвата, видна новому ведущему; поздняя — отклоняется."""
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        old = self.WF.epoch()
        self.WF.enable(old)
        await self.store.set("test_fence_state", "OLD-COMMITTED")
        await l1.release()
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l2.try_acquire())
        try:
            self.assertEqual(await self.raw.fetchval(
                "SELECT value FROM kumar_kv WHERE key = $1", "test_fence_state"), "OLD-COMMITTED")
            self.WF.enable(old)
            with self.assertRaises(self.WF.FencedWrite):
                await self.store.set("test_fence_state", "OLD-LATE")
            self.assertEqual(await self.raw.fetchval(
                "SELECT value FROM kumar_kv WHERE key = $1", "test_fence_state"), "OLD-COMMITTED")
        finally:
            await l2.release()

    async def test_concurrent_writers_and_epoch_change_never_overwrite_new_leader(self):
        """Конкурентные записи старого токена во время смены эпохи: после захвата ни одна не проходит."""
        l1 = IL.InstanceLock(DSN, TOKEN_A)
        self.assertTrue(await l1.try_acquire())
        old = self.WF.epoch()
        self.WF.enable(old)
        l2 = IL.InstanceLock(DSN, TOKEN_A)
        results = {"accepted_after_takeover": 0}

        async def old_writer(i):
            try:
                await self.store.set("test_fence_race", f"OLD-{i}")
            except self.WF.FencedWrite:
                pass
        await l1.release()
        writers = [asyncio.ensure_future(old_writer(i)) for i in range(20)]
        self.assertTrue(await l2.try_acquire())      # смена эпохи среди записей
        await asyncio.gather(*writers, return_exceptions=True)
        new = self.WF.epoch()
        self.WF.enable(new)
        try:
            await self.store.set("test_fence_race", "NEW")
            self.WF.enable(old)
            with self.assertRaises(self.WF.FencedWrite):
                await self.store.set("test_fence_race", "OLD-FINAL")
            self.assertEqual(await self.raw.fetchval(
                "SELECT value FROM kumar_kv WHERE key = $1", "test_fence_race"), "NEW")
        finally:
            await l2.release()


if __name__ == "__main__":
    unittest.main()
