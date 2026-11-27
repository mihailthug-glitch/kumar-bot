"""Kumar World, этап 2: инвентарь и дома. Чистая логика, без aiogram и сети."""
import unittest

import kumar_world as KW

TITLES = {"park": "🌳 Парк", "bank": "🏦 Банк", "school": "🏫 Школа"}
PLACES = {"park": {"level": 2}, "bank": {"level": 3}, "school": {"level": 1}}


def name_of(uid):
    return f"id{uid}"


class InventoryTests(unittest.TestCase):
    def test_grant_adds_and_stacks(self):
        root = {}
        KW.grant_item(root, 1, "kw_key", 2)
        bag = KW.grant_item(root, 1, "kw_key", 3)
        self.assertEqual(bag, {"kw_key": 5})

    def test_unknown_item_rejected(self):
        with self.assertRaisesRegex(KW.WorldError, "Такого предмета"):
            KW.grant_item({}, 1, "kw_nuke", 1)

    def test_quantity_bounds(self):
        for bad in (0, -1, KW.MAX_QTY + 1, True, "2", 1.5):
            with self.subTest(qty=bad), self.assertRaises(KW.WorldError):
                KW.grant_item({}, 1, "kw_map", bad)

    def test_slot_limit(self):
        root = {}
        items = list(KW.WORLD_ITEMS)
        bag = root.setdefault("kumar_world", {}).setdefault("inventory", {}).setdefault("1", {})
        for i in range(KW.MAX_SLOTS):
            bag[f"kw_fake_{i}"] = 1
        with self.assertRaisesRegex(KW.WorldError, "полон"):
            KW.grant_item(root, 1, items[0], 1)
        # уже имеющийся предмет всё ещё можно пополнить, если слотов не хватает
        bag.clear()
        bag["kw_map"] = 1
        for i in range(KW.MAX_SLOTS - 1):
            bag[f"kw_fake_{i}"] = 1
        self.assertEqual(KW.grant_item(root, 1, "kw_map", 1), dict(bag))

    def test_view_lists_only_known_items_with_titles(self):
        root = {}
        KW.ensure_char(root, 1, PLACES, now=0.0)
        KW.grant_item(root, 1, "kw_bike", 1)
        root["kumar_world"]["inventory"]["1"]["kw_removed_later"] = 4  # неизвестный id не показываем
        v = KW.view(root, PLACES, TITLES, 1, 0.0, name_of)
        self.assertEqual(v["inventory"], [{"id": "kw_bike", "title": "🚲 Велосипед", "qty": 1}])


class HomeTests(unittest.TestCase):
    def test_one_home_per_player_and_one_per_place(self):
        root = {}
        KW.grant_home(root, 1, "school", PLACES)
        with self.assertRaisesRegex(KW.WorldError, "уже есть дом"):
            KW.grant_home(root, 1, "bank", PLACES)
        with self.assertRaisesRegex(KW.WorldError, "занято"):
            KW.grant_home(root, 2, "school", PLACES)

    def test_closed_place_cannot_get_home(self):
        with self.assertRaisesRegex(KW.WorldError, "закрыто"):
            KW.grant_home({}, 1, "ruin", PLACES)

    def test_view_shows_home_only_while_place_open(self):
        root = {}
        KW.ensure_char(root, 1, PLACES, now=0.0)
        KW.grant_home(root, 1, "school", PLACES)
        self.assertEqual(KW.view(root, PLACES, TITLES, 1, 0.0, name_of)["home"],
                         {"place": "school", "title": "🏫 Школа"})
        closed = {k: v for k, v in PLACES.items() if k != "school"}
        self.assertIsNone(KW.view(root, closed, TITLES, 1, 0.0, name_of)["home"])


class EconomyIsolationStage2Tests(unittest.TestCase):
    def test_grants_do_not_touch_economy_state(self):
        root = {"evolution": {"treasury": 900, "buildings": {"park": {"level": 2}}}}
        before = repr(root["evolution"])
        KW.grant_item(root, 1, "kw_map", 1)
        KW.grant_home(root, 1, "bank", PLACES)
        self.assertEqual(repr(root["evolution"]), before)


if __name__ == "__main__":
    unittest.main()


class TransportTests(unittest.TestCase):
    def test_bike_shortens_cooldown(self):
        root = {}
        KW.ensure_char(root, 1, PLACES, now=0.0)
        KW.grant_item(root, 1, "kw_bike", 1)
        KW.move(root, 1, "bank", PLACES, now=100.0, titles=TITLES)
        # с велосипедом следующий переход возможен через BIKE_COOLDOWN, а не через MOVE_COOLDOWN
        KW.move(root, 1, "school", PLACES, now=100.0 + KW.BIKE_COOLDOWN, titles=TITLES)
        self.assertEqual(root["kumar_world"]["chars"]["1"]["place"], "school")

    def test_without_bike_full_cooldown(self):
        root = {}
        KW.ensure_char(root, 1, PLACES, now=0.0)
        KW.move(root, 1, "bank", PLACES, now=100.0, titles=TITLES)
        with self.assertRaisesRegex(KW.WorldError, "Подожди"):
            KW.move(root, 1, "school", PLACES, now=100.0 + KW.BIKE_COOLDOWN, titles=TITLES)
