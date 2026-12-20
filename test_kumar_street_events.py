"""Новые уличные ивенты и структура меню мини-аппа.

bot.py не импортируется в тестах (нет aiogram), поэтому нужные определения достаём через ast.
"""
import ast
import datetime
import re
import unittest

WANTED = {"_street_event", "STREET_EVENT_TYPES", "NIGHT_STREET_EVENT_TYPES", "EXTRA_DAY_EVENT_TYPES",
          "EXTRA_NIGHT_EVENT_TYPES", "NEW_YEAR_EVENT_TYPES", "is_new_year_season"}


def load_events():
    src = open("bot.py", encoding="utf-8").read()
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
        self.html = open("kumar_app.html", encoding="utf-8").read()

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
        for title in ("'Игра'", "'Люди'", "'Мой персонаж'", "'Деньги и статус'", "'Настройки'"):
            self.assertIn(title, self.html)
        self.assertNotIn("build: contacts+player", self.html)


if __name__ == "__main__":
    unittest.main()
