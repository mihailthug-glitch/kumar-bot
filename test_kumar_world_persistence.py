"""Stage 8.2: точечное сохранение позиции Kumar World.

ВАЖНО: FakePrimary — это in-memory замена интерфейса PgKV (get/set по ключу), а не PostgreSQL.
Он проверяет логику (ключи, формат, троттлинг, повторы, восстановление), но НЕ подтверждает SQL.
Проверка на реальной PostgreSQL описана отдельно в отчёте и требует DATABASE_URL.
"""
import ast
import asyncio
import json
import unittest
from pathlib import Path

import kumar_world as KW
import kumar_world_presence as P
import kumar_world_realtime as RT
import kumar_world_store as KWS

PLACES = {"park": (500.0, 420.0), "bank": (200.0, 150.0)}
ROOT = Path(__file__).parent


class FakePrimary:
    """Имитация kumar_kv: тот же интерфейс get/set, что у PgKV. Не PostgreSQL."""

    def __init__(self):
        self.data = {}
        self.sets = []
        self.fail = False

    async def get(self, key):
        if self.fail:
            raise ConnectionError("db down")
        return self.data.get(key)

    async def set(self, key, raw):
        if self.fail:
            raise ConnectionError("db down")
        self.sets.append(key)
        self.data[key] = raw


class Client:
    def __init__(self):
        self.inbox, self.closed = [], False

    async def send(self, payload):
        self.inbox.append(payload)

    async def close(self):
        self.closed = True


def make_hub(primary):
    async def persist(uid, x, y, zone):
        return await KWS.save_position(primary, uid, x, y, zone, now_wall=1000.0)
    return RT.Hub(P.World(PLACES), persist)


class StoreFormatTests(unittest.TestCase):
    def test_key_and_row_format(self):
        self.assertEqual(KWS.key_for(42), "kumar_world_pos:42")
        d = json.loads(KWS.encode(520.44, 420.0, "park", 1000.9))
        self.assertEqual(d, {"x": 520.4, "y": 420.0, "zone": "park", "ts": 1000})

    def test_decode_rejects_garbage(self):
        self.assertIsNone(KWS.decode("not json"))
        self.assertIsNone(KWS.decode('{"x": "a", "y": 1}'))
        self.assertIsNone(KWS.decode('{"x": true, "y": 1}'))
        self.assertIsNone(KWS.decode('{"x": NaN, "y": 1}'))
        self.assertIsNone(KWS.decode("[1,2]"))
        self.assertEqual(KWS.decode('{"x": 1, "y": 2, "zone": 5}'), (1.0, 2.0, None))


class StoreIOTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_then_load_roundtrip(self):
        db = FakePrimary()
        self.assertTrue(await KWS.save_position(db, 7, 530.0, 421.0, "park"))
        self.assertEqual(await KWS.load_position(db, 7), (530.0, 421.0, "park"))
        self.assertEqual(db.sets, ["kumar_world_pos:7"])

    async def test_no_database_is_not_an_error(self):
        self.assertFalse(await KWS.save_position(None, 1, 1.0, 1.0, None))
        self.assertIsNone(await KWS.load_position(None, 1))

    async def test_storage_error_is_logged_not_raised(self):
        db = FakePrimary()
        db.fail = True
        with self.assertLogs("kumar.world.store", level="ERROR"):
            self.assertFalse(await KWS.save_position(db, 1, 1.0, 1.0, None))
        with self.assertLogs("kumar.world.store", level="ERROR"):
            self.assertIsNone(await KWS.load_position(db, 1))


class PointSaveTests(unittest.IsolatedAsyncioTestCase):
    async def test_movement_inside_same_zone_writes_nothing(self):
        db = FakePrimary()
        h = make_hub(db)
        c = Client()
        await h.join(1, c.send, c.close, now=0.0, spawn=(500.0, 420.0))
        for i in range(1, 10):
            await h.handle(1, {"t": "move", "x": 500.0 + (i % 2), "y": 420.0}, now=float(i))
        self.assertEqual(db.sets, [])  # ни одного лишнего записанного шага

    async def test_flush_saves_active_player_periodically_and_only_when_changed(self):
        db = FakePrimary()
        h = make_hub(db)
        c = Client()
        await h.join(1, c.send, c.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 520.0, "y": 420.0}, now=1.0)
        self.assertEqual(await h.flush(now=10.0), 0)              # рано: интервал не прошёл
        self.assertEqual(await h.flush(now=RT.SAVE_INTERVAL + 2), 1)  # прошёл — записали
        self.assertEqual(await h.flush(now=RT.SAVE_INTERVAL * 3), 0)  # без изменений — не пишем
        self.assertEqual(len(db.sets), 1)

    async def test_zone_change_saves_with_rate_limit(self):
        db = FakePrimary()
        h = make_hub(db)
        c = Client()
        await h.join(1, c.send, c.close, now=0.0, spawn=(500.0, 420.0))   # в парке
        await h.handle(1, {"t": "move", "x": 500.0, "y": 300.0}, now=100.0)  # дорога: смена зоны
        self.assertEqual(len(db.sets), 1)
        await h.handle(1, {"t": "move", "x": 500.0, "y": 420.0}, now=101.0)  # снова в парке, через 1 с
        self.assertEqual(len(db.sets), 1)                                   # ограничено ZONE_MIN_GAP
        await h.handle(1, {"t": "move", "x": 500.0, "y": 300.0}, now=110.0)
        self.assertEqual(len(db.sets), 2)

    async def test_disconnect_always_saves(self):
        db = FakePrimary()
        h = make_hub(db)
        c = Client()
        conn = await h.join(1, c.send, c.close, now=0.0, spawn=(500.0, 420.0))
        await h.leave(1, now=5.0, conn=conn)                                # без единого движения
        self.assertEqual(len(db.sets), 1)
        self.assertEqual((await KWS.load_position(db, 1))[:2], (500.0, 420.0))

    async def test_failed_save_is_retried_on_flush(self):
        db = FakePrimary()
        h = make_hub(db)
        c = Client()
        await h.join(1, c.send, c.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 520.0, "y": 420.0}, now=1.0)
        db.fail = True
        self.assertEqual(await h.flush(now=RT.SAVE_INTERVAL + 2), 0)       # упало — позиция осталась «грязной»
        db.fail = False
        self.assertEqual(await h.flush(now=RT.SAVE_INTERVAL * 2 + 4), 1)   # повтор записал
        self.assertEqual((await KWS.load_position(db, 1))[0], 520.0)

    async def test_game_continues_when_storage_is_down(self):
        db = FakePrimary()
        db.fail = True
        h = make_hub(db)
        c = Client()
        with self.assertLogs("kumar.world.store", level="ERROR"):
            conn = await h.join(1, c.send, c.close, now=0.0, spawn=(500.0, 420.0))
            await h.handle(1, {"t": "move", "x": 520.0, "y": 420.0}, now=1.0)
            await h.leave(1, now=2.0, conn=conn)
        self.assertIn({"t": "me", "x": 520.0, "y": 420.0}, c.inbox)  # ход принят, ошибки для игрока нет


class RestoreAfterRestartTests(unittest.IsolatedAsyncioTestCase):
    async def test_position_restored_from_database_after_process_restart(self):
        db = FakePrimary()
        h1 = make_hub(db)
        a = Client()
        conn = await h1.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h1.handle(1, {"t": "move", "x": 530.0, "y": 420.0}, now=1.0)
        await h1.leave(1, now=2.0, conn=conn)
        # перезапуск процесса: новый Hub и новый World, в памяти ничего нет, остаётся только БД
        pos = await KWS.load_position(db, 1)
        h2 = make_hub(db)
        b = Client()
        await h2.join(1, b.send, b.close, now=100.0, spawn=pos[:2])
        self.assertEqual(b.inbox[0]["x"], 530.0)

    async def test_restore_skips_point_that_is_no_longer_walkable(self):
        db = FakePrimary()
        await KWS.save_position(db, 1, 900.0, 50.0, None)  # посреди нигде
        pos = await KWS.load_position(db, 1)
        h = make_hub(db)
        c = Client()
        await h.join(1, c.send, c.close, now=0.0, spawn=pos[:2])
        self.assertTrue(h.world.walkable(*h.world.authoritative(1)))


class NoFullSaveTests(unittest.TestCase):
    def test_ws_handler_never_calls_full_state_save(self):
        """Статическая проверка исходника: в обработчике WebSocket нет полного сохранения (_save)."""
        src = (ROOT / "kumar_webapp.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        handler = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.AsyncFunctionDef) and n.name == "ws_handler")
        calls = [ast.unparse(n.func) for n in ast.walk(handler) if isinstance(n, ast.Call)]
        self.assertFalse([c for c in calls if c.endswith("_save")], calls)
        persist = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.AsyncFunctionDef) and n.name == "_rt_persist")
        pcalls = [ast.unparse(n.func) for n in ast.walk(persist) if isinstance(n, ast.Call)]
        self.assertFalse([c for c in pcalls if c.endswith("_save")], pcalls)
        self.assertIn("KWS.save_position", pcalls)


if __name__ == "__main__":
    unittest.main()
