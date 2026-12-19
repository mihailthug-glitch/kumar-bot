import unittest

import kumar_autoresponder as AR
import kumar_autoresponder_outreach as OUT
import kumar_os_personal as OSP


class Mgr:
    def __init__(self):
        self.recs = {"9": {
            "autoresponder": {
                "-1": {"active": True, "title": "Друзья", "count": 3, "since": 100.0},
                "-2": {"active": False, "title": "Работа", "count": 1, "since": 300.0},
                "500": {"active": True, "title": "Аня", "count": 2, "since": 200.0, "outreach": True},
            },
            "outreach": {"-9": {"active": True, "title": "Канал", "sent": 5, "replied": 2, "since": 400.0}},
        }}
        self.clients = {}

    def _records(self):
        return self.recs

    def _mask_phone(self, p):
        return p

    def _open(self, v):
        return v


class B:
    def __init__(self):
        self.ACCOUNT_AI = Mgr()
        self.saves = []

    async def save_memory_to_storage(self, force=False, reason=None):
        self.saves.append(reason)


class DialogsTests(unittest.IsolatedAsyncioTestCase):
    def test_list_has_all_kinds_active_first_then_newest(self):
        rows = OSP.dialogs(B().ACCOUNT_AI.recs["9"])
        self.assertEqual([(r["kind"], r["key"], r["active"]) for r in rows],
                         [("comments", "-9", True), ("dialog", "500", True), ("chat", "-1", True), ("chat", "-2", False)])
        self.assertEqual(rows[0]["replied"], 2)
        self.assertEqual(rows[0]["count"], 5)

    def test_status_exposes_dialogs_and_keeps_old_autoreply_without_outreach_dialogs(self):
        st = OSP.status(B(), 9)
        self.assertEqual(len(st["dialogs"]), 4)
        self.assertEqual([a["title"] for a in st["autoreply"]], ["Друзья"])

    async def test_toggle_off_keeps_entry_and_on_restores_it(self):
        b = B()
        msg = await OSP.set_dialog(b, 9, "chat", "-1", False)
        self.assertIn("Выключено", msg)
        entry = b.ACCOUNT_AI.recs["9"]["autoresponder"]["-1"]
        self.assertFalse(entry["active"])
        self.assertEqual(entry["count"], 3)
        self.assertIn("Включено", await OSP.set_dialog(b, 9, "chat", "-1", True))
        self.assertTrue(entry["active"])
        self.assertEqual(len(b.saves), 2)

    async def test_paused_dialog_is_really_ignored_by_the_autoresponder(self):
        import types
        b = B()
        await OSP.set_dialog(b, 9, "dialog", "500", False)
        saves = []

        async def save(r):
            saves.append(r)

        async def ask(s, u, m):
            return "ответ"

        ar = AR.Autoresponder(records=b.ACCOUNT_AI._records, ask=ask, save=save)
        ev = types.SimpleNamespace(chat_id=500, out=False, raw_text="привет", is_channel=False, is_group=False,
                                   message=types.SimpleNamespace(id=1, message="привет", raw_text="привет",
                                                                 entities=[], action=None, via_bot_id=None))
        self.assertFalse(await ar.on_incoming(9, object(), ev))

    async def test_toggle_and_delete_comments_mode(self):
        b = B()
        await OSP.set_dialog(b, 9, "comments", "-9", False)
        self.assertFalse(b.ACCOUNT_AI.recs["9"]["outreach"]["-9"]["active"])
        self.assertIn("Удалено", await OSP.delete_dialog(b, 9, "comments", "-9"))
        self.assertNotIn("-9", b.ACCOUNT_AI.recs["9"]["outreach"])

    async def test_delete_removes_entry_and_wrong_kind_or_missing_is_rejected(self):
        b = B()
        await OSP.delete_dialog(b, 9, "chat", "-2")
        self.assertNotIn("-2", b.ACCOUNT_AI.recs["9"]["autoresponder"])
        with self.assertRaises(ValueError):
            await OSP.delete_dialog(b, 9, "chat", "-2")              # уже удалён
        with self.assertRaises(ValueError):
            await OSP.set_dialog(b, 9, "chat", "500", False)          # это диалог, а не чат
        with self.assertRaises(ValueError):
            await OSP.set_dialog(b, 9, "что-то", "1", True)
        with self.assertRaises(ValueError):
            await OSP.set_dialog(b, 8, "chat", "-1", True)            # чужой игрок: у него записей нет

    async def test_enabling_respects_limits(self):
        b = B()
        chats = b.ACCOUNT_AI.recs["9"]["autoresponder"]
        for i in range(AR.MAX_CHATS):
            chats[f"x{i}"] = {"active": True, "title": "x", "count": 0}
        with self.assertRaises(ValueError):
            await OSP.set_dialog(b, 9, "chat", "-2", True)            # лимит чатов
        await OSP.set_dialog(b, 9, "dialog", "500", False)
        await OSP.set_dialog(b, 9, "dialog", "500", True)             # диалоги из комментариев в лимит не входят
        modes = b.ACCOUNT_AI.recs["9"]["outreach"]
        for i in range(OUT.MAX_THREADS):
            modes[f"t{i}"] = {"active": True, "title": "t"}
        modes["-9"]["active"] = False
        with self.assertRaises(ValueError):
            await OSP.set_dialog(b, 9, "comments", "-9", True)

    def test_mini_app_has_controls_and_handlers(self):
        html = open("kumar_app.html", encoding="utf-8").read()
        for needle in ("v4_personal_dialog_toggle", "v4_personal_dialog_delete", 'data-pk="dlg_toggle"',
                       'data-pk="dlg_delete"', "payload.kind=d.dkind"):
            self.assertIn(needle, html)
        web = open("kumar_webapp.py", encoding="utf-8").read()
        self.assertIn("v4_personal_dialog_toggle", web)


if __name__ == "__main__":
    unittest.main()
