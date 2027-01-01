"""Новые уличные ивенты и структура меню мини-аппа.

bot.py не импортируется в тестах (нет aiogram), поэтому нужные определения достаём через ast.
"""
import ast
import datetime
import re
import unittest
from pathlib import Path

WANTED = {"_street_event", "STREET_EVENT_TYPES", "NIGHT_STREET_EVENT_TYPES", "EXTRA_DAY_EVENT_TYPES",
          "EXTRA_NIGHT_EVENT_TYPES", "NEW_YEAR_EVENT_TYPES", "is_new_year_season"}


def load_events():
    src = Path("bot.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    keep = []
    for node in tree.body:
        name = None
        if isinstance(node, ast.FunctionDef):
            name = node.name
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        if name in WANTED:
            keep.append(node)
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "bot.py", "exec"), ns)
    return ns


class StreetEventTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = load_events()

    def all_templates(self):
        n = self.ns
        return (n["STREET_EVENT_TYPES"] + n["NIGHT_STREET_EVENT_TYPES"] + n["EXTRA_DAY_EVENT_TYPES"]
                + n["EXTRA_NIGHT_EVENT_TYPES"] + n["NEW_YEAR_EVENT_TYPES"])

    def test_ids_are_unique(self):
        ids = [t["id"] for t in self.all_templates()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_new_events_have_valid_shape(self):
        n = self.ns
        for t in n["EXTRA_DAY_EVENT_TYPES"] + n["EXTRA_NIGHT_EVENT_TYPES"] + n["NEW_YEAR_EVENT_TYPES"]:
            self.assertTrue(t["title"] and t["desc"])
            self.assertGreaterEqual(len(t["options"]), 2)
            self.assertGreaterEqual(t["duration"], 300)
            opt_ids = [o["id"] for o in t["options"]]
            self.assertEqual(len(opt_ids), len(set(opt_ids)))
            for o in t["options"]:
                self.assertTrue(o["label"])
                self.assertTrue(0 < o["success"] < 1)
                self.assertNotIn(":", o["id"])  # callback_data разбивается по ":"

    def test_enough_new_events(self):
        n = self.ns
        self.assertGreaterEqual(len(n["EXTRA_DAY_EVENT_TYPES"]), 5)
        self.assertGreaterEqual(len(n["EXTRA_NIGHT_EVENT_TYPES"]), 3)
        self.assertGreaterEqual(len(n["NEW_YEAR_EVENT_TYPES"]), 4)

    def test_callback_data_fits_telegram_limit(self):
        for t in self.all_templates():
            for o in t["options"]:
                self.assertLessEqual(len(f"event:join:abcdef12:{o['id']}".encode()), 64)

    def test_new_year_season_window(self):
        f = self.ns["is_new_year_season"]
        self.assertTrue(f(datetime.datetime(2026, 12, 20)))
        self.assertTrue(f(datetime.datetime(2027, 1, 10)))
        self.assertFalse(f(datetime.datetime(2027, 1, 11)))
        self.assertFalse(f(datetime.datetime(2026, 12, 14)))
        self.assertFalse(f(datetime.datetime(2026, 7, 1)))


class MiniAppMenuTests(unittest.TestCase):
    def setUp(self):
        self.html = Path("kumar_app.html").read_text(encoding="utf-8")

    def test_bottom_bar_has_five_tabs(self):
        m = re.search(r"const TABS=\[(.*?)\];", self.html)
        self.assertEqual(len(re.findall(r"\['(\w+)'", m.group(1))), 5)

    def test_moved_tabs_still_have_views(self):
        m = re.search(r"const MORE_TABS=\[(.*?)\];", self.html)
        views = re.search(r"const VIEWS=\{(.*?)\};", self.html).group(1)
        for tab in re.findall(r"'(\w+)'", m.group(1)):
            self.assertRegex(views, rf"\b{tab}:", tab)

    def test_no_dead_social_button(self):
        self.assertNotIn('data-tab="social"', self.html)
        self.assertNotIn('data-tab=\\"social\\"', self.html)

    def test_menu_is_grouped_into_sections(self):
        catalog = self.html.split("function k3Catalog(){", 1)[1].split("const K3_DEFAULT_PINS", 1)[0]
        for title in ("'Район и люди'", "'Игры и работа'", "'Персонаж'", "'Экономика'", "'Приложения и настройки'"):
            self.assertIn(title, catalog)
        for route in ("live", "world", "city", "kumreddit", "contacts", "work", "move", "player", "pay", "shop", "os"):
            self.assertRegex(catalog, rf"\['{route}',")
        self.assertIn("if(m.is_admin||m.is_owner)groups.push", catalog)
        self.assertNotIn("build: contacts+player", self.html)

class RetiredStreetEventsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import asyncio
        from types import SimpleNamespace
        self.accounts = {11: {"balance": 1000, "authority": 100}, 12: {"balance": 2000, "authority": 200}}
        self.event = {"id": "old", "ends_ts": 100, "options": [{"id": "a", "success": .8}],
                      "participants": {"11": {"option": "a", "bal0": 1000, "auth0": 100}}}
        self.root = {"active_events": [self.event], "events_today_count": 1}
        self.saves = []
        async def save(**kw):
            self.saves.append(kw)
        # No bot in this namespace: any unprompted message will fail.
        self.ns = {"asyncio": asyncio, "random": SimpleNamespace(random=lambda: .1, uniform=lambda a,b:a),
                   "get_global_data": lambda: self.root, "get_user_economy": self.accounts.__getitem__,
                   "now_local": lambda: SimpleNamespace(timestamp=lambda: 101), "save_memory_to_storage": save}
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        keep = [n for n in tree.body if getattr(n, "name", "") in ("spawn_street_event", "settle_retired_street_events", "street_events_loop")]
        exec(compile(ast.Module(body=keep,type_ignores=[]),"bot.py","exec"),self.ns)

    async def test_old_participant_is_settled_once_without_message(self):
        await self.ns["street_events_loop"]()
        self.assertEqual(self.accounts[11],{"balance":1010,"authority":101})
        self.assertEqual(self.root["active_events"],[])
        self.assertEqual(self.saves,[{"force":True,"reason":"Завершение старого уличного ивента"}])
        await self.ns["street_events_loop"]()
        self.assertEqual(len(self.saves),1)
        self.assertEqual(self.accounts[11]["balance"],1010)

    async def test_empty_state_does_not_spawn_or_poll(self):
        self.root["active_events"]=[]
        self.assertIsNone(self.ns["spawn_street_event"]())
        await self.ns["street_events_loop"]()
        self.assertEqual(self.saves,[])
        self.assertEqual(self.root["events_today_count"],1)

    def test_not_due_preserved(self):
        self.assertFalse(self.ns["settle_retired_street_events"](self.root,99))
        self.assertEqual(self.root["active_events"],[self.event])
        self.assertEqual(self.accounts[11]["balance"],1000)

    def test_exception_does_not_partially_award(self):
        self.event["participants"]["12"]={"option":"a","bal0":"broken","auth0":200}
        with self.assertRaises(ValueError):
            self.ns["settle_retired_street_events"](self.root,101)
        self.assertEqual(self.accounts[11]["balance"],1000)
        self.assertEqual(self.root["active_events"],[self.event])

    def test_old_buttons_and_api_closed_newyear_unaffected(self):
        source=Path("bot.py").read_text(encoding="utf-8")
        html=Path("kumar_app.html").read_text(encoding="utf-8")
        web=Path("kumar_webapp.py").read_text(encoding="utf-8")
        self.assertNotIn("'menu:event'", source)
        self.assertNotIn('BotCommand(command="event"',source)
        self.assertNotIn("Ивент заспавнен",source)
        self.assertNotIn('data-ev=',html)
        self.assertIn('"event": None',web)
        self.assertIn('raise ApiError("Старые уличные ивенты отключены.")',web)
        self.assertIn('NY.watch(',source)
        self.assertIn('NY.play(econ',web)


if __name__ == "__main__":
    unittest.main()
