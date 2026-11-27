"""Истечение присутствия: отключившийся игрок удаляется из памяти после PRESENCE_TTL.
Использует реальный Hub и World, без aiohttp (транспорт заменён функциями send/close)."""
import asyncio
import unittest

import kumar_world_presence as P
import kumar_world_realtime as RT


def _fake_conn(log):
    async def send(payload):
        log.append(payload)

    async def close():
        pass
    return send, close


class ExpiryTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnected_player_is_forgotten_after_ttl(self):
        world = P.World({"park": (100.0, 100.0)})
        async def persist(*a):
            pass
        hub = RT.Hub(world, persist)
        log1, log2 = [], []
        s1, c1 = _fake_conn(log1)
        s2, c2 = _fake_conn(log2)
        conn1 = await hub.join(1, s1, c1, 0.0)
        await hub.leave(1, 1.0, conn1)
        self.assertIn(1, world.players)           # сразу после отключения запись ещё есть (переподключение)
        await hub.join(2, s2, c2, P.PRESENCE_TTL + 5.0)   # следующий вход после TTL
        self.assertNotIn(1, world.players)        # давно ушедший удалён
        self.assertIn(2, world.players)


if __name__ == "__main__":
    unittest.main()
