"""МОДЕЛИРОВАНИЕ гонки записи при потере блокировки. Не реальный PostgreSQL.

Модель повторяет семантику PostgreSQL, на которую опирается защита:
- FOR SHARE на строку эпохи держится до фиксации транзакции записи;
- захват эпохи (UPDATE той же строки) ждёт, пока все держатели FOR SHARE завершатся;
- запись сверяет токен под FOR SHARE, поэтому устаревший токен отклоняется.
Реальную семантику проверяет test_instance_lock_pg.py (нужен TEST_DATABASE_URL)."""
import asyncio
import unittest

import kumar_write_fence as WF


class RowLock:
    """Блокировка строки: много держателей SHARE, либо один EXCLUSIVE. Ожидание — как в PostgreSQL."""

    def __init__(self):
        self.shared = 0
        self.exclusive = False
        self.cond = asyncio.Condition()

    async def acquire_shared(self):
        async with self.cond:
            await self.cond.wait_for(lambda: not self.exclusive)
            self.shared += 1

    async def release_shared(self):
        async with self.cond:
            self.shared -= 1
            self.cond.notify_all()

    async def acquire_exclusive(self):
        async with self.cond:
            await self.cond.wait_for(lambda: self.shared == 0 and not self.exclusive)
            self.exclusive = True

    async def release_exclusive(self):
        async with self.cond:
            self.exclusive = False
            self.cond.notify_all()


class FakeDB:
    """Модель kumar_kv: строка эпохи + данные. Не PostgreSQL."""

    def __init__(self):
        self.epoch = 0
        self.data = {}
        self.row = RowLock()

    async def claim_epoch(self):
        await self.row.acquire_exclusive()           # UPDATE эпохи ждёт начатые записи
        try:
            self.epoch += 1
            return self.epoch
        finally:
            await self.row.release_exclusive()

    async def write_fenced(self, my_epoch, key, value, gate=None):
        """Как PgKV.set: FOR SHARE, проверка токена, запись, фиксация (выход из блокировки)."""
        await self.row.acquire_shared()
        try:
            if self.epoch != my_epoch:
                raise WF.FencedWrite("устаревший токен эпохи")
            if gate is not None:
                await gate.wait()                    # запись уже начата, фиксация отложена
            self.data[key] = value                   # фиксация
        finally:
            await self.row.release_shared()

    async def write_unfenced(self, key, value, gate=None):
        """Контрольный случай: старая схема (проверка в Python, запись без токена в БД)."""
        if gate is not None:
            await gate.wait()
        self.data[key] = value


class FencingSimulationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        WF.reset_for_tests()

    def tearDown(self):
        WF.reset_for_tests()

    async def test_inflight_write_of_old_leader_cannot_overwrite_new_leader(self):
        db = FakeDB()
        old_epoch = await db.claim_epoch()                  # старый ведущий
        gate = asyncio.Event()
        # 1-2. запись старого начата (проверка прошла, фиксация отложена) ...
        old_write = asyncio.ensure_future(db.write_fenced(old_epoch, "memory", "OLD-LATE", gate=gate))
        await asyncio.sleep(0.01)
        # 3. блокировка потеряна; новый экземпляр пытается захватить эпоху
        new_claim = asyncio.ensure_future(db.claim_epoch())
        await asyncio.sleep(0.02)
        self.assertFalse(new_claim.done(), "захват эпохи не должен проходить, пока запись старого в процессе")
        # 4-5. запись старого фиксируется ДО захвата; только потом новый получает эпоху
        gate.set()
        await old_write
        new_epoch = await asyncio.wait_for(new_claim, 2)
        self.assertEqual(db.data["memory"], "OLD-LATE")     # новый ведущий увидит зафиксированное
        self.assertEqual(new_epoch, old_epoch + 1)
        # новый ведущий записал своё
        await db.write_fenced(new_epoch, "memory", "NEW")
        # поздняя попытка старого после захвата отклоняется
        with self.assertRaises(WF.FencedWrite):
            await db.write_fenced(old_epoch, "memory", "OLD-AGAIN")
        self.assertEqual(db.data["memory"], "NEW")          # данные нового ведущего не перезаписаны

    async def test_write_started_after_takeover_is_rejected(self):
        db = FakeDB()
        old_epoch = await db.claim_epoch()
        new_epoch = await db.claim_epoch()
        with self.assertRaises(WF.FencedWrite):
            await db.write_fenced(old_epoch, "memory", "STALE")
        self.assertNotIn("memory", db.data)

    async def test_standby_cannot_claim_before_inflight_write_finishes(self):
        db = FakeDB()
        old_epoch = await db.claim_epoch()
        gate = asyncio.Event()
        w = asyncio.ensure_future(db.write_fenced(old_epoch, "backup", "B", gate=gate))
        await asyncio.sleep(0.01)
        claim = asyncio.ensure_future(db.claim_epoch())
        await asyncio.sleep(0.02)
        self.assertFalse(claim.done())
        gate.set()
        await w
        await asyncio.wait_for(claim, 2)
        self.assertEqual(db.data["backup"], "B")

    async def test_control_without_token_reproduces_overwrite(self):
        """Контроль: без токена в БД поздняя запись старого перезаписывает данные нового.
        Доказывает, что тест выше действительно ловит гонку, а не проходит по совпадению."""
        db = FakeDB()
        gate = asyncio.Event()
        old = asyncio.ensure_future(db.write_unfenced("memory", "OLD-LATE", gate=gate))
        await asyncio.sleep(0.01)
        await db.write_unfenced("memory", "NEW")            # новый ведущий записал
        gate.set()
        await old
        self.assertEqual(db.data["memory"], "OLD-LATE")     # потеря данных нового ведущего

    async def test_python_flag_alone_is_not_enough(self):
        """Флаг WF.check проходит до начала записи; без токена в БД гонка остаётся."""
        db = FakeDB()
        old_epoch = await db.claim_epoch()
        WF.check()                                          # флаг ещё открыт
        gate = asyncio.Event()
        w = asyncio.ensure_future(db.write_fenced(old_epoch, "memory", "OLD", gate=gate))
        await asyncio.sleep(0.01)
        WF.close("блокировка потеряна")                    # флаг закрылся уже во время записи
        claim = asyncio.ensure_future(db.claim_epoch())    # новый ведущий ждёт завершения записи
        await asyncio.sleep(0.01)
        gate.set()
        await w                                             # токен защитил: запись дошла ДО захвата
        new_epoch = await asyncio.wait_for(claim, 2)
        self.assertEqual(db.data["memory"], "OLD")
        self.assertGreater(new_epoch, old_epoch)


if __name__ == "__main__":
    unittest.main()
