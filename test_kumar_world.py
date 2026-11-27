"""Тесты Kumar World, этап 1. Без aiogram и без сети: логика модуля чистая."""
import inspect
import unittest

import kumar_world as KW

TITLES = {"park": "🌳 Парк", "bank": "🏦 Банк", "school": "🏫 Школа", "ruin": "🏚 Руина"}
# Открытые места: уровень выше 0. Руины сюда не попадают (фильтр делает webapp).
PLACES = {"park": {"level": 2}, "bank": {"level": 3}, "school": {"level": 1}}
NAMES = {1: "Алиса", 2: "Борис", 3: "Вера"}


def name_of(uid):
    return NAMES.get(uid, f"id{uid}")


class CharTests(unittest.TestCase):
    def test_first_visit_creates_char_at_park_once(self):
        root = {}
        self.assertTrue(KW.ensure_char(root, 1, PLACES, now=1000.0))
        self.assertFalse(KW.ensure_char(root, 1, PLACES, now=1001.0))
        ch = root["kumar_world"]["chars"]["1"]
        self.assertEqual(ch["place"], "park")
        self.assertEqual(ch["avatar"], KW.AVATARS[0])

    def test_start_place_falls_back_when_park_missing(self):
        root = {}
        KW.ensure_char(root, 1, {"school": {"level": 1}}, now=0.0)
        self.assertEqual(root["kumar_world"]["chars"]["1"]["place"], "school")

    def test_no_open_places_gives_no_place(self):
        root = {}
        KW.ensure_char(root, 1, {}, now=0.0)
        self.assertIsNone(root["kumar_world"]["chars"]["1"]["place"])

    def test_uid_is_normalised_to_int_key(self):
        root = {}
        KW.ensure_char(root, "7", PLACES, now=0.0)
        self.assertIn("7", root["kumar_world"]["chars"])


class MoveTests(unittest.TestCase):
    def setUp(self):
        self.root = {}
        KW.ensure_char(self.root, 1, PLACES, now=0.0)

    def test_move_to_open_place_works(self):
        ch = KW.move(self.root, 1, "bank", PLACES, now=100.0, titles=TITLES)
        self.assertEqual(ch["place"], "bank")
        self.assertEqual(ch["last_move"], 100.0)

    def test_unknown_or_ruined_place_is_rejected(self):
        with self.assertRaises(KW.WorldError):
            KW.move(self.root, 1, "ruin", PLACES, now=100.0, titles=TITLES)
        with self.assertRaises(KW.WorldError):
            KW.move(self.root, 1, "not_a_building", PLACES, now=100.0, titles=TITLES)
        with self.assertRaises(KW.WorldError):
            KW.move(self.root, 1, "", PLACES, now=100.0, titles=TITLES)

    def test_same_place_is_rejected(self):
        with self.assertRaisesRegex(KW.WorldError, "Ты уже здесь"):
            KW.move(self.root, 1, "park", PLACES, now=100.0, titles=TITLES)

    def test_cooldown_blocks_fast_steps_and_then_allows(self):
        KW.move(self.root, 1, "bank", PLACES, now=100.0, titles=TITLES)
        with self.assertRaisesRegex(KW.WorldError, "Подожди"):
            KW.move(self.root, 1, "school", PLACES, now=101.0, titles=TITLES)
        ch = KW.move(self.root, 1, "school", PLACES, now=100.0 + KW.MOVE_COOLDOWN, titles=TITLES)
        self.assertEqual(ch["place"], "school")

    def test_move_without_character_is_rejected(self):
        with self.assertRaisesRegex(KW.WorldError, "Сначала открой"):
            KW.move({}, 99, "bank", PLACES, now=0.0, titles=TITLES)

    def test_feed_is_capped(self):
        t = 0.0
        for i in range(KW.FEED_KEEP + 5):
            t += KW.MOVE_COOLDOWN
            KW.move(self.root, 1, "bank" if i % 2 == 0 else "park", PLACES, now=t, titles=TITLES)
        self.assertEqual(len(self.root["kumar_world"]["feed"]), KW.FEED_KEEP)


class AvatarTests(unittest.TestCase):
    def test_only_whitelisted_avatars(self):
        root = {}
        KW.ensure_char(root, 1, PLACES, now=0.0)
        KW.set_avatar(root, 1, KW.AVATARS[3], now=1.0)
        self.assertEqual(root["kumar_world"]["chars"]["1"]["avatar"], KW.AVATARS[3])
        with self.assertRaises(KW.WorldError):
            KW.set_avatar(root, 1, "<img src=x onerror=alert(1)>", now=2.0)


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.root = {}
        self.now = 10_000.0
        KW.ensure_char(self.root, 1, PLACES, now=self.now)
        KW.ensure_char(self.root, 2, PLACES, now=self.now)
        KW.ensure_char(self.root, 3, PLACES, now=self.now)
        KW.move(self.root, 2, "bank", PLACES, now=self.now, titles=TITLES)

    def test_view_shows_places_presence_and_me(self):
        v = KW.view(self.root, PLACES, TITLES, 1, self.now, name_of)
        by_id = {p["id"]: p for p in v["places"]}
        self.assertEqual(set(by_id), {"park", "bank", "school"})
        self.assertTrue(by_id["park"]["here"])
        self.assertEqual(by_id["park"]["present"], 2)  # Алиса и Вера в парке
        self.assertEqual(by_id["bank"]["present"], 1)  # Борис
        self.assertEqual(v["me"]["place"], "park")
        self.assertEqual(v["cooldown"], 0)

    def test_other_players_exclude_me_and_carry_names(self):
        v = KW.view(self.root, PLACES, TITLES, 1, self.now, name_of)
        names = sorted(p["name"] for p in v["players"])
        self.assertEqual(names, ["Борис", "Вера"])
        self.assertNotIn("Алиса", names)

    def test_stale_players_are_hidden(self):
        later = self.now + KW.PRESENCE_TTL + 1
        KW.ensure_char(self.root, 1, PLACES, now=later)  # Алиса активна, остальные — нет
        v = KW.view(self.root, PLACES, TITLES, 1, later, name_of)
        self.assertEqual(v["players"], [])

    def test_cooldown_reported_after_move(self):
        KW.move(self.root, 1, "school", PLACES, now=self.now, titles=TITLES)
        v = KW.view(self.root, PLACES, TITLES, 1, self.now + 1, name_of)
        self.assertEqual(v["cooldown"], KW.MOVE_COOLDOWN - 1)

    def test_feed_is_newest_first_with_names_and_titles(self):
        KW.move(self.root, 1, "school", PLACES, now=self.now + 10, titles=TITLES)
        v = KW.view(self.root, PLACES, TITLES, 1, self.now + 11, name_of)
        self.assertEqual(v["feed"][0]["name"], "Алиса")
        self.assertEqual(v["feed"][0]["place_title"], "🏫 Школа")

    def test_feed_hides_events_at_places_that_closed(self):
        KW.move(self.root, 1, "school", PLACES, now=self.now + 10, titles=TITLES)
        closed = {k: v for k, v in PLACES.items() if k != "school"}
        v = KW.view(self.root, closed, TITLES, 1, self.now + 11, name_of)
        self.assertTrue(all(ev["place_title"] != "🏫 Школа" for ev in v["feed"]))


class EconomyIsolationTests(unittest.TestCase):
    """Инвариант этапа 1: модуль не трогает напасы, казну и город."""

    def test_module_source_never_touches_economy_or_city(self):
        src = inspect.getsource(KW)
        for forbidden in ("debit", "credit", "treasury", "kumar_tx", "kumar_evolution",
                          "balance", "napas", "buildings"):
            self.assertNotIn(forbidden, src, f"kumar_world must not reference {forbidden!r}")

    def test_actions_do_not_modify_evolution_state(self):
        root = {"evolution": {"treasury": 500, "buildings": {"park": {"level": 2}}}}
        before = repr(root["evolution"])
        KW.ensure_char(root, 1, PLACES, now=0.0)
        KW.move(root, 1, "bank", PLACES, now=10.0, titles=TITLES)
        KW.set_avatar(root, 1, KW.AVATARS[1], now=11.0)
        KW.view(root, PLACES, TITLES, 1, 12.0, name_of)
        self.assertEqual(repr(root["evolution"]), before)


if __name__ == "__main__":
    unittest.main()
