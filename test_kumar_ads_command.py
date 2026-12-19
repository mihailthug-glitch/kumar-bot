"""`.реклама` в личном режиме: не молчит при ошибках, первая публикация сразу, ошибка видна в статусе."""
import asyncio
import types
import unittest

import test_kumar_account_autoreply_wiring as W


class AdsCommandTests(W.AutoreplyWiringTests):
    async def _cmd(self):
        ok, detail = await self.mgr._start_account(7)
        self.assertTrue(ok, detail)
        client = W.FakeTG.instances[0]
        return client, next(cb for cb, ev in client.handlers if ev.kwargs.get("outgoing"))

    async def test_ads_set_up_and_first_post_is_immediate(self):
        client, on_command = await self._cmd()
        e = W.CmdEvent(".реклама 20 Купи слона")
        await on_command(e)
        self.assertIn("Первая публикация уходит сразу", e.edits[-1][0])
        ad = self.mgr._records()["7"]["scheduled_ads"]["-100"]
        self.assertLessEqual(ad["next_at"], __import__("time").time())
        for _ in range(30):
            if any(m[0] == -100 for m in client.sent):
                break
            await asyncio.sleep(0.05)
        posts = [m for m in client.sent if m[0] == -100]
        self.assertEqual(posts[0][:2], (-100, "Купи слона"))

    async def test_save_failure_does_not_silence_the_command(self):
        client, on_command = await self._cmd()

        async def boom(force=False, reason=None):
            raise RuntimeError("storage down")
        self.app.save_memory_to_storage = boom
        e = W.CmdEvent(".реклама 20 текст")
        await on_command(e)
        self.assertIn("Реклама настроена", e.edits[-1][0])
        self.assertIn("не удалось сохранить", e.edits[-1][0])

    async def test_unexpected_error_is_shown_in_chat(self):
        client, on_command = await self._cmd()

        async def broken(*a, **k):
            raise ValueError("oops")
        self.mgr._handle_ads_command = broken
        e = W.CmdEvent(".реклама 20 текст")
        await on_command(e)
        self.assertIn("Команда не выполнилась: ValueError", e.edits[-1][0])

    async def test_status_shows_last_send_error(self):
        client, on_command = await self._cmd()

        async def fail(chat_id, text, **kw):
            raise PermissionError("write forbidden")
        client.send_message = fail
        await on_command(W.CmdEvent(".реклама 20 текст"))
        for _ in range(40):
            if self.mgr._records()["7"]["scheduled_ads"]["-100"].get("last_error"):
                break
            await asyncio.sleep(0.05)
        e = W.CmdEvent(".реклама статус")
        await on_command(e)
        self.assertIn("Последняя ошибка", e.edits[-1][0])
        self.assertIn("PermissionError", e.edits[-1][0])


# Базовый класс нужен только ради asyncSetUp: его собственные тесты тут не гоняем.
for _name in [n for n in dir(W.AutoreplyWiringTests) if n.startswith("test_")]:
    setattr(AdsCommandTests, _name, None)
if __name__ == "__main__":
    unittest.main()
