"""Логика блокировки экземпляра с ФЕЙКОВЫМ соединением. Это НЕ проверка PostgreSQL.
Реальный advisory lock проверяет test_instance_lock_pg.py (нужен TEST_DATABASE_URL)."""
import asyncio
import unittest

import kumar_instance_lock as IL


class FakeConn:
    def __init__(self, grant=True, heartbeat_ok=True):
        self.grant = grant
        self.heartbeat_ok = heartbeat_ok
        self.closed = False
        self.unlocked = 0
        self.listeners = []

    def transaction(self):
        class _Tx:
            async def __aenter__(_s):
                return _s

            async def __aexit__(_s, *a):
                return False
        return _Tx()

    async def execute(self, sql, *args):
        return "OK"

    async def fetchval(self, sql, *args):
        if "pg_try_advisory_lock" in sql:
            return self.grant
        if "pg_advisory_unlock" in sql:
            self.unlocked += 1
            return True
        if "UPDATE kumar_kv" in sql:            # захват эпохи: токен "счётчик:nonce"
            self.epoch = getattr(self, "epoch", 0) + 1
            return f"{self.epoch}:nonce{self.epoch}"
        if sql.strip() == "SELECT 1":
            if not self.heartbeat_ok:
                raise ConnectionError("gone")
            return 1
        raise AssertionError(sql)

    def is_closed(self):
        return self.closed

    async def close(self):
        self.closed = True

    def terminate(self):
        self.closed = True

    def add_termination_listener(self, cb):
        self.listeners.append(cb)

    def drop(self):
        self.closed = True
        for cb in self.listeners:
            cb(self)


class SharedLockServer:
    """Фейк PostgreSQL: одна блокировка на ключ, соединения видят общее состояние."""

    def __init__(self):
        self.owner = {}

    async def connect(self, dsn):
        server = self

        class Conn(FakeConn):
            async def fetchval(self, sql, *args):
                key = args[0] if args else None
                if "pg_try_advisory_lock" in sql:
                    if key in server.owner and server.owner[key] is not self:
                        return False
                    server.owner[key] = self
                    return True
                if "pg_advisory_unlock" in sql:
                    if server.owner.get(key) is self:
                        del server.owner[key]
                    return True
                return await super().fetchval(sql, *args)
        return Conn()


def factory(conns):
    async def connect(dsn):
        return conns.pop(0)
    return connect


class KeyTests(unittest.TestCase):
    def test_key_is_deterministic_and_token_specific(self):
        a1 = IL.lock_key_for_token("111:AAA-token")
        a2 = IL.lock_key_for_token("111:AAA-token")
        b = IL.lock_key_for_token("222:BBB-token")
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b)
        self.assertTrue(-2**63 <= a1 < 2**63)

    def test_token_is_not_exposed_in_key_or_errors(self):
        token = "123456:SECRET-TOKEN-VALUE"
        key = IL.lock_key_for_token(token)
        self.assertNotIn("SECRET", str(key))
        with self.assertRaises(ValueError) as ctx:
            IL.lock_key_for_token("")
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_lock_object_does_not_print_token(self):
        lock = IL.InstanceLock("postgres://x", "123:SECRET-TOKEN-VALUE")
        self.assertNotIn("SECRET", repr(vars(lock)).replace("_key", ""))


class OneShotGateTests(unittest.TestCase):
    def test_second_take_is_refused_until_reset(self):
        g = IL.OneShotGate()
        self.assertTrue(g.try_take())
        self.assertFalse(g.try_take())
        self.assertFalse(g.try_take())
        g.reset()
        self.assertTrue(g.try_take())


class LockLogicTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_acquires_second_is_busy(self):
        first = FakeConn(grant=True)
        second = FakeConn(grant=False)
        l1 = IL.InstanceLock("dsn", "T1", connect=factory([first]))
        l2 = IL.InstanceLock("dsn", "T1", connect=factory([second]))
        self.assertTrue(await l1.try_acquire())
        self.assertFalse(await l2.try_acquire())
        self.assertTrue(second.closed)          # busy-соединение не держим открытым
        await l1.release()

    async def test_release_is_idempotent_and_unlocks(self):
        c = FakeConn()
        lock = IL.InstanceLock("dsn", "T1", connect=factory([c]))
        await lock.try_acquire()
        await lock.release()
        await lock.release()
        self.assertEqual(c.unlocked, 1)
        self.assertFalse(lock.held())

    async def test_lost_connection_triggers_on_lost_and_not_held(self):
        c = FakeConn()
        lost = []

        async def on_lost():
            lost.append(True)
        lock = IL.InstanceLock("dsn", "T1", connect=factory([c]), on_lost=on_lost)
        await lock.try_acquire()
        self.assertTrue(lock.held())
        c.drop()                                 # termination listener
        await asyncio.sleep(0.01)
        self.assertEqual(lost, [True])
        self.assertFalse(lock.held())

    async def test_heartbeat_failure_triggers_on_lost(self):
        c = FakeConn(heartbeat_ok=False)
        lost = []

        async def on_lost():
            lost.append(True)
        lock = IL.InstanceLock("dsn", "T1", connect=factory([c]), on_lost=on_lost,
                               heartbeat_seconds=0.01, heartbeat_timeout=0.5)
        await lock.try_acquire()
        await asyncio.sleep(0.1)
        self.assertEqual(lost, [True])
        self.assertFalse(lock.held())

    async def test_acquire_blocking_waits_until_released(self):
        server = SharedLockServer()
        l1 = IL.InstanceLock("dsn", "T1", connect=server.connect)
        self.assertTrue(await l1.try_acquire())
        l2 = IL.InstanceLock("dsn", "T1", connect=server.connect)
        task = asyncio.ensure_future(l2.acquire_blocking(retry_seconds=0.01))
        await asyncio.sleep(0.05)
        self.assertFalse(task.done())            # блокировка занята первым экземпляром
        await l1.release()                       # первый отпускает
        await asyncio.wait_for(task, 2)
        self.assertTrue(l2.held())
        await l2.release()

    async def test_different_tokens_are_independent(self):
        a = FakeConn(grant=True)
        b = FakeConn(grant=True)
        la = IL.InstanceLock("dsn", "TOKEN-A", connect=factory([a]))
        lb = IL.InstanceLock("dsn", "TOKEN-B", connect=factory([b]))
        self.assertTrue(await la.try_acquire())
        self.assertTrue(await lb.try_acquire())
        await la.release()
        await lb.release()


import kumar_write_fence as WF
import kumar_storage as KS


class WriteFenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        WF.reset_for_tests()

    def tearDown(self):
        WF.reset_for_tests()

    async def test_loss_closes_fence_synchronously_before_callback(self):
        c = FakeConn()
        seen = []

        async def on_lost():
            seen.append(WF.is_closed())
        lock = IL.InstanceLock("dsn", "T1", connect=factory([c]), on_lost=on_lost)
        await lock.try_acquire()
        self.assertFalse(WF.is_closed())
        c.drop()
        await asyncio.sleep(0.01)
        self.assertTrue(WF.is_closed())
        self.assertEqual(seen, [True])           # к моменту остановки запись уже закрыта

    async def test_pg_write_refused_when_fenced(self):
        WF.close("тест")
        with self.assertRaises(WF.FencedWrite):
            await KS.PgKV("postgres://unused").set("kumar_memory_v1", "{}")

    async def test_storage_save_returns_false_when_fenced(self):
        WF.close("тест")
        store = KS.Storage(primary=KS.PgKV("postgres://unused"), mirror=None)
        self.assertFalse(await store.save("kumar_memory_v1", "{}", force=True))

    async def test_release_does_not_close_fence(self):
        c = FakeConn()
        lock = IL.InstanceLock("dsn", "T1", connect=factory([c]))
        await lock.try_acquire()
        await lock.release()
        self.assertFalse(WF.is_closed())         # штатная остановка не закрывает запись


class LockDsnTests(unittest.TestCase):
    def test_explicit_direct_url_wins(self):
        env = {"DATABASE_URL": "postgres://u@ep-x-pooler.neon.tech/db",
               "INSTANCE_LOCK_DATABASE_URL": "postgres://u@ep-x.neon.tech/db"}
        self.assertEqual(IL.resolve_lock_dsn(env), "postgres://u@ep-x.neon.tech/db")

    def test_pooler_without_explicit_url_is_refused(self):
        env = {"DATABASE_URL": "postgres://u@ep-x-pooler.neon.tech/db"}
        with self.assertRaises(IL.LockConfigError) as ctx:
            IL.resolve_lock_dsn(env)
        self.assertNotIn("postgres://", str(ctx.exception))   # адрес не попадает в сообщение

    def test_direct_database_url_is_used(self):
        self.assertEqual(IL.resolve_lock_dsn({"DATABASE_URL": "postgres://u@ep-x.neon.tech/db"}),
                         "postgres://u@ep-x.neon.tech/db")

    def test_no_database_fails_closed_by_default(self):
        with self.assertRaises(IL.LockConfigError):
            IL.resolve_lock_dsn({})

    def test_unsafe_single_instance_requires_explicit_opt_in(self):
        self.assertIsNone(IL.resolve_lock_dsn({"ALLOW_UNSAFE_SINGLE_INSTANCE": "1"}))


import kumar_storage as KS2


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class RecordingConn:
    """Фейк соединения asyncpg: записывает SQL в порядке выполнения, отдаёт заданное значение эпохи."""

    def __init__(self, row=None):
        self.row = row
        self.sql = []

    def transaction(self):
        return _Tx()

    async def fetchval(self, sql, *args):
        self.sql.append(sql)
        if "UPDATE kumar_kv" in sql:
            return "7:abc"
        return self.row

    async def execute(self, sql, *args):
        self.sql.append(sql)
        return "OK"


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Acq:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _Acq()


class PgWritePathTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        WF.reset_for_tests()

    def tearDown(self):
        WF.reset_for_tests()

    async def test_enforced_write_checks_token_under_share_lock_before_insert(self):
        conn = RecordingConn(row="3:abc")
        store = KS2.PgKV("postgres://unused")
        store._pool = FakePool(conn)
        WF.enable("3:abc")
        await store.set("kumar_memory_v1", "{}")
        self.assertIn("FOR SHARE", conn.sql[0])               # токен под блокировкой строки
        self.assertIn("INSERT INTO kumar_kv", conn.sql[1])    # запись только после проверки

    async def test_stale_token_is_rejected_by_db_check_without_insert(self):
        conn = RecordingConn(row="4:xyz")                     # в БД уже другая эпоха
        store = KS2.PgKV("postgres://unused")
        store._pool = FakePool(conn)
        WF.enable("3:abc")
        with self.assertRaises(WF.FencedWrite):
            await store.set("kumar_memory_v1", "{}")
        self.assertFalse(any("INSERT" in q for q in conn.sql))

    async def test_missing_epoch_row_rejects_write(self):
        conn = RecordingConn(row=None)
        store = KS2.PgKV("postgres://unused")
        store._pool = FakePool(conn)
        WF.enable("1:abc")
        with self.assertRaises(WF.FencedWrite):
            await store.set("k", "v")

    async def test_without_lock_writes_keep_old_behaviour(self):
        conn = RecordingConn(row=None)
        store = KS2.PgKV("postgres://unused")
        store._pool = FakePool(conn)
        await store.set("k", "v")                             # защита не включена (нет блокировки)
        self.assertFalse(any("FOR SHARE" in q for q in conn.sql))
        self.assertTrue(any("INSERT INTO kumar_kv" in q for q in conn.sql))

    async def test_epoch_claim_waits_with_timeout_and_increments(self):
        conn = RecordingConn()
        epoch = await IL._claim_epoch(conn)
        self.assertEqual(epoch, "7:abc")
        self.assertTrue(any("lock_timeout" in q for q in conn.sql))
        self.assertTrue(any("UPDATE kumar_kv" in q and "bigint + 1" in q for q in conn.sql))
        self.assertTrue(any("gen_random_uuid" in q for q in conn.sql))           # токен не повторяется
        self.assertTrue(any("ON CONFLICT (key) DO NOTHING" in q for q in conn.sql))  # строку не пересоздаём


class SameDatabaseTests(unittest.TestCase):
    def test_pooler_and_direct_same_db_is_accepted(self):
        self.assertTrue(IL.same_database(
            "postgres://u:p@ep-x.neon.tech/neondb?sslmode=require",
            "postgres://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require"))

    def test_different_database_is_refused(self):
        env = {"DATABASE_URL": "postgres://u@ep-x.neon.tech/prod",
               "INSTANCE_LOCK_DATABASE_URL": "postgres://u@ep-x.neon.tech/other"}
        with self.assertRaises(IL.LockConfigError):
            IL.resolve_lock_dsn(env)


class FencedUpdateGuardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        WF.reset_for_tests()

    def tearDown(self):
        WF.reset_for_tests()

    async def test_update_dropped_after_lock_loss(self):
        called = []

        async def handler(event, data):
            called.append(event)
        WF.close("тест")
        self.assertIsNone(await WF.update_guard(handler, "update", {}))
        self.assertEqual(called, [])

    async def test_update_handled_while_lock_held(self):
        called = []

        async def handler(event, data):
            called.append(event)
            return "ok"
        self.assertEqual(await WF.update_guard(handler, "update", {}), "ok")
        self.assertEqual(called, ["update"])


class TokenFormatTests(unittest.TestCase):
    def setUp(self):
        WF.reset_for_tests()

    def tearDown(self):
        WF.reset_for_tests()

    def test_bare_counter_is_refused(self):
        with self.assertRaises(ValueError):
            WF.enable(3)

    def test_token_with_nonce_is_accepted(self):
        WF.enable("3:9f2c")
        self.assertTrue(WF.enforced())
        self.assertEqual(WF.epoch(), "3:9f2c")


if __name__ == "__main__":
    unittest.main()
