import ast
import asyncio
import copy
import logging
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import kumar_monitor as M
from aiohttp import web


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def test_permissions_are_read_only(self):
        memory = {"_global": {"economy": {"2": {"role": "admin"}, "3": {"role": "owner"},
                                          5: {"role": "admin"}, "6": {"role": "user"}},
                              "admins": [4]}}
        before = copy.deepcopy(memory)
        for uid in (1, 2, 3, 4, 5):
            self.assertTrue(M.allowed(memory, uid, 1))
        for uid in (6, 7):
            self.assertFalse(M.allowed(memory, uid, 1))
        self.assertEqual(memory, before)
        self.assertFalse(M.allowed({}, 7, 1))

    async def test_postgres_only_queries_existing_pool(self):
        pool = SimpleNamespace(fetchval=AsyncMock(return_value=1))
        self.assertIn("OK", await M.postgres(SimpleNamespace(_pool=pool)))
        pool.fetchval.assert_awaited_once_with("SELECT 1", timeout=M.PROBE_TIMEOUT)
        self.assertIn("не открыт", await M.postgres(SimpleNamespace(_pool=None)))
        self.assertIn("Не настроен", await M.postgres(None))

    async def test_errors_and_timeout_do_not_leak_secrets(self):
        async def fail():
            raise ValueError("postgres://secret")
        self.assertNotIn("secret", await M._probe(fail))
        with patch.object(M, "PROBE_TIMEOUT", .01):
            self.assertIn("Таймаут", await M._probe(lambda: asyncio.sleep(1)))

    async def test_miniapp_http_local_and_unexpected_status(self):
        app = web.Application()
        async def index(request):
            return web.Response(text="<html>OK</html>", content_type="text/html")
        app.router.add_get("/app", index)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        try:
            port = runner.addresses[0][1]
            scope, result = await M.mini_app("", port)
            self.assertEqual(scope, "Локальный")
            self.assertIn("OK", result)
        finally:
            await runner.cleanup()
        self.assertIn("Ошибка", (await M.mini_app("", port))[1])
        self.assertIn("Некорректный", (await M.mini_app("https://user:secret@example.com", port))[1])
        self.assertIn("Некорректный", (await M.mini_app("http://example.com", port))[1])

    async def test_cache_and_refresh_single_flight(self):
        monitor = M.Monitor()
        pool = SimpleNamespace(fetchval=AsyncMock(return_value=1))
        bot = SimpleNamespace(get_me=AsyncMock(return_value=object()))
        kwargs = dict(storage=SimpleNamespace(primary=SimpleNamespace(_pool=pool)),
                      bot=bot, webapp_url="", port=8080, admin_log=["[12] [ERR] private"])
        monitor.errors.emit(logging.LogRecord("test", logging.ERROR, "", 1, "SECRET", (), None))
        with patch.object(M, "host_metrics", AsyncMock(return_value=["CPU: 10%"])), \
             patch.object(M, "mini_app", AsyncMock(return_value=("Локальный", "OK"))):
            answers = await asyncio.gather(*(monitor.snapshot(**kwargs) for _ in range(10)))
            self.assertEqual(len(set(answers)), 1)
            pool.fetchval.assert_awaited_once()
            bot.get_me.assert_awaited_once()
            self.assertIn("Ошибок в буфере админки: 1", answers[0])
            self.assertIn("логов с запуска: 1", answers[0])
            self.assertNotIn("SECRET", answers[0])
            self.assertNotIn("private", answers[0])
            monitor._sampled -= M.CACHE_SECONDS
            await monitor.snapshot(**kwargs)
            self.assertEqual(pool.fetchval.await_count, 2)

    def test_logging_factory_preserves_handlers_and_counts_only_errors(self):
        monitor = M.Monitor()
        original = logging.getLogRecordFactory()
        handlers = list(logging.getLogger().handlers)
        try:
            monitor.install()
            installed = logging.getLogRecordFactory()
            monitor.install()
            self.assertIs(logging.getLogRecordFactory(), installed)
            for level in (logging.WARNING, logging.ERROR, logging.CRITICAL):
                record = installed("name", level, "", 1, "secret", (), None)
                self.assertEqual(record.msg, "secret")
            self.assertEqual(monitor.errors.count, 2)
            self.assertEqual(logging.getLogger().handlers, handlers)
        finally:
            logging.setLogRecordFactory(original)

    async def test_host_metrics_and_missing_proc(self):
        metrics = await M.host_metrics()
        self.assertEqual(len(metrics), 5)
        self.assertTrue(any("RAM" in x for x in metrics))
        with patch.object(M, "_read", side_effect=OSError):
            metrics = await M.host_metrics()
        self.assertIn("CPU (сервер): н/д", metrics)

    async def test_callback_security_and_wiring(self):
        # Exercise the actual handler without importing bot.py (which has startup side effects).
        source = Path(__file__).with_name("bot.py").read_text()
        tree = ast.parse(source)
        handler = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
                       and n.name == "admin_monitor_callback")
        parent = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
                      and n.name == "admin_callback_handler")
        self.assertEqual(parent.body[0].test.comparators[0].value, 'adm:monitor')
        self.assertIn('callback_data="adm:monitor"', source)
        class Message:
            def __init__(self, chat_id, chat_type):
                self.chat = SimpleNamespace(id=chat_id, type=chat_type)
                self.edit_text = AsyncMock()
        class TelegramBadRequest(Exception):
            pass
        memory = {"_global": {"admins": [2]}}
        snap = AsyncMock(return_value="OK")
        env = dict(types=SimpleNamespace(Message=Message, CallbackQuery=object),
                   kumar_monitor=M, LONG_TERM_MEMORY=memory, OWNER_TELEGRAM_ID=1,
                   MONITOR=SimpleNamespace(snapshot=snap), STORAGE=None, bot=None,
                   WEBAPP_URL="", os=__import__("os"), ADMIN_ACTION_LOG=[],
                   InlineKeyboardMarkup=lambda **kw: kw, InlineKeyboardButton=lambda **kw: kw,
                   TelegramBadRequest=TelegramBadRequest)
        exec(compile(ast.Module(body=[handler], type_ignores=[]), "bot.py", "exec"), env)
        for uid, chat_id, chat_type in [(3, 3, "private"), (2, -100, "group"), (2, 3, "private")]:
            cb = SimpleNamespace(from_user=SimpleNamespace(id=uid),
                                 message=Message(chat_id, chat_type), answer=AsyncMock())
            await env["admin_monitor_callback"](cb)
            cb.answer.assert_awaited_once()
            cb.message.edit_text.assert_not_awaited()
        snap.assert_not_awaited()
        cb = SimpleNamespace(from_user=SimpleNamespace(id=2),
                             message=Message(2, "private"), answer=AsyncMock())
        await env["admin_monitor_callback"](cb)
        cb.message.edit_text.assert_awaited_once()
        cb.message.edit_text.reset_mock()
        async def revoked(**kwargs):
            memory["_global"]["admins"].clear()
            return "OK"
        snap.side_effect = revoked
        await env["admin_monitor_callback"](cb)
        cb.message.edit_text.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
