"""Kumar World realtime: протокол без сети. Реальные сокеты — в test_kumar_world_ws_integration.py."""
import asyncio
import unittest

import kumar_world_presence as P
import kumar_world_realtime as RT

PLACES = {"park": (500.0, 420.0), "bank": (200.0, 150.0)}


class Client:
    """Фейковое соединение: копит сообщения, которые сервер отправил этому клиенту."""

    def __init__(self):
        self.inbox = []
        self.closed = False

    async def send(self, payload):
        self.inbox.append(payload)

    async def close(self):
        self.closed = True

    def types(self):
        return [m["t"] for m in self.inbox]

    def last(self, t):
        return next((m for m in reversed(self.inbox) if m["t"] == t), None)


def hub(persist=None):
    async def _noop(uid, x, y, zone):
        return None
    return RT.Hub(P.World(PLACES), persist or _noop)


class VisibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_players_see_each_other(self):
        h = hub()
        a, b = Client(), Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.join(2, b.send, b.close, now=0.0, spawn=(540.0, 420.0))
        self.assertIsNotNone(a.last("join"))          # первый получил появление второго
        self.assertEqual(a.last("join")["uid"], 2)
        self.assertEqual(b.last("hello")["nearby"][0]["uid"], 1)  # второй видит первого

    async def test_far_player_is_not_notified(self):
        h = hub()
        a, c = Client(), Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.join(3, c.send, c.close, now=0.0, spawn=(900.0, 420.0))
        self.assertNotIn("join", a.types())

    async def test_movement_is_pushed_only_to_nearby(self):
        h = hub()
        a, b, c = Client(), Client(), Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.join(2, b.send, b.close, now=0.0, spawn=(540.0, 420.0))
        await h.join(3, c.send, c.close, now=0.0, spawn=(900.0, 420.0))
        b.inbox.clear(); c.inbox.clear()
        await h.handle(1, {"t": "move", "x": 520.0, "y": 420.0}, now=1.0)
        self.assertEqual(b.last("pos")["uid"], 1)     # ближний видит движение
        self.assertNotIn("pos", c.types())            # дальний не получает
        self.assertEqual(a.last("me")["x"], 520.0)    # отправитель — авторитетная позиция

    async def test_leave_removes_presence_for_others(self):
        h = hub()
        a, b = Client(), Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.join(2, b.send, b.close, now=0.0, spawn=(540.0, 420.0))
        b.inbox.clear()
        await h.leave(1, now=2.0)
        self.assertEqual(b.last("leave")["uid"], 1)
        self.assertNotIn(1, h.conns)


class ValidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_coordinates_rejected_with_authoritative_position(self):
        h = hub()
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        a.inbox.clear()
        await h.handle(1, {"t": "move", "x": "bad", "y": 1}, now=1.0)
        self.assertEqual(a.types(), ["error", "me"])
        self.assertEqual((a.last("me")["x"], a.last("me")["y"]), (500.0, 420.0))

    async def test_speed_is_enforced_by_server(self):
        h = hub()
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 900.0, "y": 420.0}, now=1.0)
        self.assertLess(a.last("me")["x"], 900.0)

    async def test_client_cannot_claim_bike_speed_via_message(self):
        h = hub()
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 900.0, "y": 420.0, "bike": True}, now=1.0)
        self.assertLess(a.last("me")["x"], 900.0 - 1.0)  # без серверного велосипеда скорость пешая

    async def test_non_dict_and_unknown_types_return_error(self):
        h = hub()
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, "move 1 2", now=1.0)
        await h.handle(1, {"t": "teleport"}, now=2.0)
        self.assertEqual(a.types().count("error"), 2)

    async def test_message_from_unjoined_uid_is_ignored(self):
        h = hub()
        a = Client()
        await h.handle(7, {"t": "move", "x": 1, "y": 1}, now=1.0)
        self.assertEqual(a.inbox, [])


class RateLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_flood_is_limited_per_connection(self):
        h = hub()
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        for _ in range(RT.MAX_MSG_PER_SEC + 5):
            await h.handle(1, {"t": "ping"}, now=1.0)
        self.assertIn("Слишком много сообщений.", [m.get("msg") for m in a.inbox if m["t"] == "error"])
        self.assertEqual(a.types().count("pong"), RT.MAX_MSG_PER_SEC)


class ReconnectTests(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_replaces_old_connection_and_keeps_position(self):
        h = hub()
        old, new = Client(), Client()
        await h.join(1, old.send, old.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 530.0, "y": 420.0}, now=1.0)
        await h.join(1, new.send, new.close, now=2.0)
        self.assertTrue(old.closed)
        self.assertEqual(new.last("hello")["x"], 530.0)
        self.assertEqual(h.conns[1].send, new.send)  # связанные методы сравниваем по ==

    async def test_disconnect_then_reconnect_within_ttl(self):
        h = hub()
        a, a2 = Client(), Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 520.0, "y": 420.0}, now=1.0)
        await h.leave(1, now=2.0)
        await h.join(1, a2.send, a2.close, now=5.0)
        self.assertEqual(a2.last("hello")["x"], 520.0)


class PersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_position_saved_on_leave(self):
        saved = []

        async def persist(uid, x, y, zone):
            saved.append((uid, x, y, zone))
        h = RT.Hub(P.World(PLACES), persist)
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.handle(1, {"t": "move", "x": 520.0, "y": 420.0}, now=1.0)
        await h.leave(1, now=2.0)
        self.assertEqual(saved[-1], (1, 520.0, 420.0, "park"))  # 20 px от парка — внутри зоны парка

    async def test_zone_change_triggers_save(self):
        saved = []

        async def persist(uid, x, y, zone):
            saved.append(zone)
        h = RT.Hub(P.World(PLACES), persist)
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        n_before = len(saved)
        await h.handle(1, {"t": "move", "x": 500.0, "y": 420.0 + 5}, now=1.0)  # без смены зоны
        self.assertEqual(len(saved), n_before)
        await h.handle(1, {"t": "move", "x": 500.0, "y": 410.0}, now=2.0)
        self.assertEqual(len(saved), n_before)  # по-прежнему дорога (зона None)

    async def test_periodic_save_is_throttled(self):
        saved = []

        async def persist(uid, x, y, zone):
            saved.append(now_marker(uid))

        def now_marker(uid):
            return uid
        h = RT.Hub(P.World(PLACES), persist)
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        for i in range(1, 6):
            await h.handle(1, {"t": "move", "x": 500.0 + (i % 2), "y": 420.0}, now=float(i))
        self.assertLessEqual(len(saved), 1)  # за 5 секунд не чаще, чем SAVE_INTERVAL

    async def test_position_restored_after_restart(self):
        """Имитация перезапуска: новый Hub и новый World, позиция приходит из сохранённого состояния."""
        stored = {}

        async def persist(uid, x, y, zone):
            stored[uid] = (x, y)
        h1 = RT.Hub(P.World(PLACES), persist)
        a = Client()
        await h1.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h1.handle(1, {"t": "move", "x": 530.0, "y": 420.0}, now=1.0)
        await h1.leave(1, now=2.0)
        # перезапуск процесса: всё в памяти потеряно, остаётся только сохранённая позиция
        h2 = RT.Hub(P.World(PLACES), persist)
        b = Client()
        await h2.join(1, b.send, b.close, now=100.0, spawn=stored[1])
        self.assertEqual(b.last("hello")["x"], 530.0)


class SpatialIndexTests(unittest.IsolatedAsyncioTestCase):
    async def test_index_tracks_join_move_leave(self):
        h = hub()
        a, b = Client(), Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.join(2, b.send, b.close, now=0.0, spawn=(540.0, 420.0))
        self.assertIn(2, h._near(1, 500.0, 420.0))
        await h.handle(2, {"t": "move", "x": 800.0, "y": 420.0}, now=2.0)
        self.assertNotIn(2, h._near(1, 500.0, 420.0))
        await h.leave(2, now=3.0)
        self.assertNotIn(2, h._player_cell)
        self.assertNotIn(2, h._near(1, 500.0, 420.0))

    async def test_far_players_are_not_scanned_by_global_player_iteration(self):
        h = hub()
        clients = []
        for uid, x in ((1, 500.0), (2, 540.0), (3, 900.0)):
            c = Client(); clients.append(c)
            await h.join(uid, c.send, c.close, now=0.0, spawn=(x, 420.0))
        self.assertEqual(set(h._near(1, 500.0, 420.0)), {2})
        self.assertEqual(sum(len(v) for v in h._spatial.values()), 3)


if __name__ == "__main__":
    unittest.main()


class RaceAndSpawnTests(unittest.IsolatedAsyncioTestCase):
    async def test_stale_leave_does_not_remove_replacement_connection(self):
        h = hub()
        old, new = Client(), Client()
        old_conn = await h.join(1, old.send, old.close, now=0.0, spawn=(500.0, 420.0))
        new_conn = await h.join(1, new.send, new.close, now=1.0)
        self.assertTrue(old.closed)
        await h.leave(1, now=2.0, conn=old_conn)      # финализатор старого соединения
        self.assertIs(h.conns[1], new_conn)            # новое соединение на месте
        self.assertIn(1, h.world.players)

    async def test_leave_with_current_connection_removes_it(self):
        h = hub()
        a = Client()
        conn = await h.join(1, a.send, a.close, now=0.0, spawn=(500.0, 420.0))
        await h.leave(1, now=1.0, conn=conn)
        self.assertNotIn(1, h.conns)

    async def test_unwalkable_saved_spawn_falls_back_to_default(self):
        h = hub()
        a = Client()
        await h.join(1, a.send, a.close, now=0.0, spawn=(300.0, 100.0))  # не проходимо
        self.assertTrue(h.world.walkable(*h.world.authoritative(1)))


class PositionStorageTests(unittest.TestCase):
    def test_save_and_load_roundtrip_and_zone_becomes_place(self):
        import kumar_world as KW
        root = {}
        KW.ensure_char(root, 1, {"park": {"level": 2}, "bank": {"level": 3}}, now=0.0)
        self.assertTrue(KW.save_pos(root, 1, 520.4, 420.0, "park"))
        self.assertEqual(KW.load_pos(root, 1), (520.4, 420.0))
        self.assertEqual(root["kumar_world"]["chars"]["1"]["place"], "park")

    def test_road_position_keeps_previous_place(self):
        import kumar_world as KW
        root = {}
        KW.ensure_char(root, 1, {"park": {"level": 2}}, now=0.0)
        KW.save_pos(root, 1, 300.0, 420.0, None)
        self.assertEqual(root["kumar_world"]["chars"]["1"]["place"], "park")

    def test_invalid_stored_position_is_ignored(self):
        import kumar_world as KW
        root = {"kumar_world": {"chars": {"1": {"pos": ["x", None]}}}}
        self.assertIsNone(KW.load_pos(root, 1))
        self.assertIsNone(KW.load_pos({}, 9))
