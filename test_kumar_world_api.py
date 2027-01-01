"""Kumar World: проверка API через настоящий диспетчер kumar_webapp.dispatch.

Что проверяем: подпись initData (авторизация как в остальном Mini App), GET/POST,
серверные проверки, кулдаун, закрытые здания, присутствие двух игроков, и то, что
напасы игроков от действий в Kumar World не меняются.
Внешние пакеты (aiohttp, aiogram, telethon) в песочнице могут отсутствовать:
тогда подставляются заглушки. Логика от заглушек не зависит.
"""
import hashlib
import hmac
import json
import sys
import time
import types
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from urllib.parse import urlencode


class _Stub(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Stub(name)

    def __call__(self, *a, **k):
        return _Stub("stub")


_STUBBED = []
for _m in ("aiohttp", "aiohttp.web", "telethon", "telethon.sync", "telethon.tl",
           "telethon.tl.types", "telethon.tl.functions", "telethon.errors", "aiogram",
           "aiogram.types", "aiogram.filters", "aiogram.enums", "aiogram.exceptions",
           "cryptography", "cryptography.fernet", "google", "google.genai", "yt_dlp",
           "edge_tts", "asyncpg"):
    try:
        __import__(_m)
    except ImportError:
        sys.modules[_m] = _Stub(_m)
        _STUBBED.append(_m)

import kumar_webapp as W  # noqa: E402

# Заглушки нужны только для импорта webapp. Убираем их, чтобы не влиять на другие тесты
# в том же процессе (например, test_kumar_chat должен видеть отсутствие пакета как раньше).
for _m in _STUBBED:
    sys.modules.pop(_m, None)

TOKEN = "123456:TEST-TOKEN"


def make_init(uid, name, token=TOKEN, auth_date=None):
    """Подписывает initData тем же способом, что Telegram (как проверяет validate_init_data)."""
    pairs = {
        "auth_date": str(int(auth_date or time.time())),
        "user": json.dumps({"id": uid, "first_name": name}, ensure_ascii=False),
    }
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(pairs)


class FakeBot:
    """Минимальный стенд вместо bot.py: хранит данные в памяти и отдаёт управляемое время."""

    def __init__(self):
        self.BOT_TOKEN = TOKEN
        self.TITLE_THRESHOLDS = []
        self.root = {}
        self.econ = {}
        self.now = 1_000_000.0

    def get_global_data(self):
        return self.root

    def get_user_economy(self, uid, name=None):
        return self.econ.setdefault(int(uid), {"balance": 5000, "nickname": "", "auth": 0})

    def now_local(self):
        return SimpleNamespace(timestamp=lambda: self.now)

    def resolve_user_display_name(self, uid_str, with_prefix=False):
        return f"Игрок{uid_str}"

    def accrue_kebab_shops(self):
        return False


async def _noop_save():
    return None


class WorldApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.B = FakeBot()
        self.api = W.KumarWebApi(self.B, world_enabled=True)
        self.api._save = _noop_save  # сохранение на диск в тестах не нужно
        self.limiter = W.RateLimiter(limit=1000, window=1.0)
        # Гарантируем, что есть открытый парк и банк, а школа — разрушена
        from kumar_evolution import ensure_state
        self.st = ensure_state(self.B.root, self.B.now)
        self.st["buildings"]["bank"]["level"] = max(1, int(self.st["buildings"]["bank"]["level"]))
        self.st["buildings"]["park"]["level"] = max(1, int(self.st["buildings"]["park"]["level"]))

    def auth(self, uid, name="Тест"):
        return "tma " + make_init(uid, name)

    async def call(self, method, uid, body=None, name="world"):
        # World-only fixture deliberately has no holiday persistence. Holiday
        # integration has its own tests with a fixed Warsaw clock.
        with patch.object(W.NY, "active", return_value=False):
            return await W.dispatch(self.api, self.limiter, method, name,
                                    self.auth(uid) if uid else "", body if body is not None else {})

    async def test_unauthenticated_request_is_rejected(self):
        status, data = await W.dispatch(self.api, self.limiter, "GET", "world", "", {})
        self.assertEqual(status, 401)
        self.assertFalse(data["ok"])

    async def test_forged_signature_is_rejected(self):
        bad = "tma " + make_init(1, "Тест", token="999:WRONG")
        status, _ = await W.dispatch(self.api, self.limiter, "GET", "world", bad, {})
        self.assertEqual(status, 401)

    async def test_get_world_creates_character_and_returns_snapshot(self):
        status, data = await self.call("GET", 1)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        w = data["world"]
        self.assertEqual(w["me"]["place"], "park")
        self.assertIn("park", [p["id"] for p in w["places"]])
        self.assertIn("kumar_world", self.B.root)

    async def test_move_to_open_place_changes_position(self):
        await self.call("GET", 1)
        status, data = await self.call("POST", 1, {"action": "move", "place": "bank"})
        self.assertEqual(status, 200)
        self.assertEqual(data["world"]["me"]["place"], "bank")
        self.assertTrue(data["world"]["cooldown"] > 0)

    async def test_cooldown_is_enforced_by_server(self):
        await self.call("GET", 1)
        await self.call("POST", 1, {"action": "move", "place": "bank"})
        status, data = await self.call("POST", 1, {"action": "move", "place": "park"})
        self.assertEqual(status, 400)
        self.assertIn("Подожди", data["msg"])
        self.B.now += W.KW.MOVE_COOLDOWN
        status, data = await self.call("POST", 1, {"action": "move", "place": "park"})
        self.assertEqual(status, 200)

    async def test_ruined_building_cannot_be_entered(self):
        self.st["buildings"]["school"]["level"] = 0
        await self.call("GET", 1)
        status, data = await self.call("POST", 1, {"action": "move", "place": "school"})
        self.assertEqual(status, 400)
        self.assertIn("закрыто", data["msg"])

    async def test_invalid_avatar_and_unknown_action_rejected(self):
        await self.call("GET", 1)
        status, _ = await self.call("POST", 1, {"action": "avatar", "avatar": "<script>"})
        self.assertEqual(status, 400)
        status, _ = await self.call("POST", 1, {"action": "teleport", "place": "bank"})
        self.assertEqual(status, 400)

    async def test_avatar_change_is_saved_and_returned(self):
        await self.call("GET", 1)
        status, data = await self.call("POST", 1, {"action": "avatar", "avatar": W.KW.AVATARS[2]})
        self.assertEqual(status, 200)
        self.assertEqual(data["world"]["me"]["avatar"], W.KW.AVATARS[2])

    async def test_two_players_see_each_other_on_map(self):
        await self.call("GET", 1)
        await self.call("GET", 2)
        await self.call("POST", 2, {"action": "move", "place": "bank"})
        status, data = await self.call("GET", 1)
        self.assertEqual(status, 200)
        names = [p["name"] for p in data["world"]["players"]]
        self.assertIn("Игрок2", names)
        bank = next(p for p in data["world"]["places"] if p["id"] == "bank")
        self.assertEqual(bank["present"], 1)

    async def test_world_actions_never_change_napas(self):
        await self.call("GET", 1)
        await self.call("GET", 2)
        before = {uid: dict(econ) for uid, econ in self.B.econ.items()}
        treasury_before = int(self.st.get("treasury", 0))
        await self.call("POST", 1, {"action": "move", "place": "bank"})
        self.B.now += W.KW.MOVE_COOLDOWN
        await self.call("POST", 1, {"action": "move", "place": "park"})
        await self.call("POST", 1, {"action": "avatar", "avatar": W.KW.AVATARS[1]})
        await self.call("GET", 2)
        for uid, econ in before.items():
            self.assertEqual(self.B.econ[uid], econ, f"economy of {uid} changed")
        self.assertEqual(int(self.st.get("treasury", 0)), treasury_before)

    async def test_private_names_are_not_allowed_as_methods(self):
        status, _ = await W.dispatch(self.api, self.limiter, "POST", "_world", self.auth(1), {})
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
