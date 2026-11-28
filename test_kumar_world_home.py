"""Kumar World: улучшение дома, мебель, приватность, посещение, подозрительные покупки."""
import unittest

import kumar_evolution as E
import kumar_world as KW
import kumar_world_economy as KWE
import kumar_world_home as KWH

NOW = 1_000_000.0


def owned_home():
    root = {}
    st = E.ensure_state(root, NOW)
    for bid in ("school", "bank"):
        st["buildings"][bid]["level"] = 3
        st["buildings"][bid]["disabled"] = False
    st["treasury"] = 0
    econ = {"balance": 10_000_000}
    KWE.buy_home(root, st, econ, 1, "school", "home-buy", NOW)
    return root, st, econ


class UpgradeTests(unittest.TestCase):
    def test_upgrade_priced_by_city_curve_and_credits_treasury(self):
        root, st, econ = owned_home()
        before_bal, before_tr = econ["balance"], st["treasury"]
        price = E.stage_cost("school", 1, E.cost_mult(st, "school"))
        r = KWH.upgrade_home(root, st, econ, 1, "up-1", NOW)
        self.assertEqual(r["level"], 2)
        self.assertEqual(r["price"], price)
        self.assertEqual(econ["balance"], before_bal - price)
        self.assertEqual(st["treasury"], before_tr + price)

    def test_insufficient_balance_changes_nothing(self):
        root, st, econ = owned_home()
        econ["balance"] = 1
        with self.assertRaises(KWH.HomeError):
            KWH.upgrade_home(root, st, econ, 1, "up-2", NOW)
        self.assertEqual(KWH.home_view(root, 1)["level"], 1)

    def test_max_level_enforced(self):
        root, st, econ = owned_home()
        for i in range(KWH.HOME_MAX_LEVEL - 1):
            KWH.upgrade_home(root, st, econ, 1, f"m-{i}", NOW)
        with self.assertRaisesRegex(KWH.HomeError, "максимального"):
            KWH.upgrade_home(root, st, econ, 1, "m-x", NOW)

    def test_closed_building_blocks_upgrade(self):
        root, st, econ = owned_home()
        st["buildings"]["school"]["level"] = 0
        with self.assertRaisesRegex(KWH.HomeError, "закрыто"):
            KWH.upgrade_home(root, st, econ, 1, "up-3", NOW)

    def test_repeated_upgrade_tx_not_charged_twice(self):
        root, st, econ = owned_home()
        KWH.upgrade_home(root, st, econ, 1, "same", NOW)
        bal = econ["balance"]
        self.assertEqual(KWH.upgrade_home(root, st, econ, 1, "same", NOW), {"duplicate": True})
        self.assertEqual(econ["balance"], bal)

    def test_no_home_no_upgrade(self):
        root, st, econ = owned_home()
        with self.assertRaisesRegex(KWH.HomeError, "нет дома"):
            KWH.upgrade_home(root, st, econ, 2, "up-4", NOW)


class FurnitureTests(unittest.TestCase):
    def test_furniture_consumes_inventory_item_and_enters_interior(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_sofa", "f-buy", NOW)
        KWH.place_furniture(root, 1, "kw_furn_sofa", "f-place", NOW)
        self.assertNotIn("kw_furn_sofa", root["kumar_world"]["inventory"]["1"])
        self.assertEqual(KWH.home_view(root, 1)["interior"][0]["id"], "kw_furn_sofa")

    def test_cannot_place_missing_item_or_non_furniture(self):
        root, st, econ = owned_home()
        with self.assertRaisesRegex(KWH.HomeError, "нет в инвентаре"):
            KWH.place_furniture(root, 1, "kw_furn_lamp", "f-2", NOW)
        KW.grant_item(root, 1, "kw_map", 1)
        with self.assertRaisesRegex(KWH.HomeError, "не мебель"):
            KWH.place_furniture(root, 1, "kw_map", "f-3", NOW)

    def test_interior_capacity(self):
        root, st, econ = owned_home()
        for i in range(KWH.MAX_FURNITURE):
            KW.grant_item(root, 1, "kw_furn_lamp", 1)
            KWH.place_furniture(root, 1, "kw_furn_lamp", f"fp-{i}", NOW)
        KW.grant_item(root, 1, "kw_furn_lamp", 1)
        with self.assertRaisesRegex(KWH.HomeError, "нет места"):
            KWH.place_furniture(root, 1, "kw_furn_lamp", "fp-x", NOW)


class PrivacyAndVisitTests(unittest.TestCase):
    def test_nobody_mode_blocks_guests_but_not_owner(self):
        root, st, econ = owned_home()
        KWH.set_privacy(root, 1, "nobody")
        with self.assertRaisesRegex(KWH.HomeError, "закрыл"):
            KWH.visit_home(root, st, 2, 1)
        self.assertTrue(KWH.visit_home(root, st, 1, 1)["owner_is_me"])

    def test_all_mode_allows_visit(self):
        root, st, econ = owned_home()
        v = KWH.visit_home(root, st, 2, 1)
        self.assertEqual(v["place"], "school")
        self.assertFalse(v["owner_is_me"])

    def test_visit_is_read_only(self):
        root, st, econ = owned_home()
        bal, tr = econ["balance"], st["treasury"]
        KWH.visit_home(root, st, 2, 1)
        self.assertEqual(econ["balance"], bal)
        self.assertEqual(st["treasury"], tr)

    def test_visit_to_closed_home_rejected(self):
        root, st, econ = owned_home()
        st["buildings"]["school"]["level"] = 0
        with self.assertRaisesRegex(KWH.HomeError, "недоступен"):
            KWH.visit_home(root, st, 2, 1)

    def test_invalid_privacy_rejected(self):
        root, st, econ = owned_home()
        with self.assertRaises(KWH.HomeError):
            KWH.set_privacy(root, 1, "public")

    def test_friends_mode_allows_only_friends(self):
        root, st, econ = owned_home()
        KW.ensure_char(root, 2, {"school": {"level": 1}}, now=0.0)
        KW.ensure_char(root, 3, {"school": {"level": 1}}, now=0.0)
        KWH.set_privacy(root, 1, "friends")
        with self.assertRaisesRegex(KWH.HomeError, "только для друзей"):
            KWH.visit_home(root, st, 3, 1)
        KWH.add_friend(root, 1, 2)
        self.assertEqual(KWH.visit_home(root, st, 2, 1)["place"], "school")
        KWH.remove_friend(root, 1, 2)
        with self.assertRaises(KWH.HomeError):
            KWH.visit_home(root, st, 2, 1)

    def test_friendship_is_mutual_and_needs_existing_players(self):
        root, st, econ = owned_home()
        KW.ensure_char(root, 2, {"school": {"level": 1}}, now=0.0)
        KWH.add_friend(root, 1, 2)
        self.assertTrue(KWH.is_friend(root, 2, 1))
        with self.assertRaisesRegex(KWH.HomeError, "не заходил"):
            KWH.add_friend(root, 1, 99)
        with self.assertRaisesRegex(KWH.HomeError, "себя"):
            KWH.add_friend(root, 1, 1)

    def test_visit_without_home(self):
        root, st, econ = owned_home()
        with self.assertRaisesRegex(KWH.HomeError, "нет дома"):
            KWH.visit_home(root, st, 2, 3)


class SuspiciousTests(unittest.TestCase):
    def test_burst_of_purchases_is_flagged(self):
        root, st, econ = owned_home()
        econ["balance"] = 10_000_000
        for i in range(KWH.SUSPICIOUS_BURST):
            KWE.buy_item(root, st, econ, 1, "kw_key", f"b-{i}", NOW + i)
        flags = KWH.suspicious(root, NOW + KWH.SUSPICIOUS_BURST)
        self.assertTrue(any(f["uid"] == "1" for f in flags))

    def test_spread_out_purchases_not_flagged(self):
        root, st, econ = owned_home()
        econ["balance"] = 10_000_000
        for i in range(KWH.SUSPICIOUS_BURST):
            KWE.buy_item(root, st, econ, 1, "kw_key", f"s-{i}", NOW + i * 1000)
        self.assertEqual(KWH.suspicious(root, NOW + 10_000), [])


if __name__ == "__main__":
    unittest.main()

class RoomLayoutTests(unittest.TestCase):
    def test_room_layout_exposes_stable_positions_for_owned_furniture(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_sofa", "room-buy-sofa", NOW)
        KWH.place_furniture(root, 1, "kw_furn_sofa", "room-place-sofa", NOW)
        room = KWH.home_view(root, 1)["room"]
        self.assertEqual(room["level"], 1)
        self.assertEqual(room["capacity"], KWH.MAX_FURNITURE)
        self.assertEqual(room["furniture"][0]["id"], "kw_furn_sofa")
        self.assertGreaterEqual(room["furniture"][0]["x"], 0)
        self.assertLessEqual(room["furniture"][0]["x"], 100)
        self.assertGreaterEqual(room["furniture"][0]["y"], 0)
        self.assertLessEqual(room["furniture"][0]["y"], 100)

    def test_guest_visit_returns_same_room_layout_without_mutating_home(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_lamp", "room-buy-lamp", NOW)
        KWH.place_furniture(root, 1, "kw_furn_lamp", "room-place-lamp", NOW)
        owner_room = KWH.home_view(root, 1)["room"]
        guest_visit = KWH.visit_home(root, st, 2, 1)
        self.assertEqual(guest_visit["room"], owner_room)
        self.assertEqual(guest_visit["owner_uid"], "1")
        self.assertFalse(guest_visit["owner_is_me"])

class FurniturePlacementTests(unittest.TestCase):
    def test_owner_can_move_and_rotate_furniture_and_layout_is_persisted(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_sofa", "move-buy", NOW)
        KWH.place_furniture(root, 1, "kw_furn_sofa", "move-place", NOW)
        result = KWH.move_furniture(root, 1, 0, 34, 62, 90)
        self.assertEqual(result["room"]["furniture"][0]["x"], 34)
        self.assertEqual(result["room"]["furniture"][0]["y"], 62)
        self.assertEqual(result["room"]["furniture"][0]["rotation"], 90)
        self.assertEqual(KWH.visit_home(root, st, 2, 1)["room"], result["room"])

    def test_guest_cannot_move_furniture(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_lamp", "guest-buy", NOW)
        KWH.place_furniture(root, 1, "kw_furn_lamp", "guest-place", NOW)
        with self.assertRaisesRegex(KWH.HomeError, "нет дома"):
            KWH.move_furniture(root, 2, 0, 40, 40, 0)

    def test_invalid_slot_and_out_of_room_coordinates_rejected(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_lamp", "bounds-buy", NOW)
        KWH.place_furniture(root, 1, "kw_furn_lamp", "bounds-place", NOW)
        with self.assertRaisesRegex(KWH.HomeError, "не найден"):
            KWH.move_furniture(root, 1, 3, 40, 40, 0)
        with self.assertRaisesRegex(KWH.HomeError, "за пределами"):
            KWH.move_furniture(root, 1, 0, 2, 40, 0)

    def test_legacy_home_without_saved_positions_still_has_layout(self):
        root, st, econ = owned_home()
        KWE.buy_item(root, st, econ, 1, "kw_furn_lamp", "legacy-buy", NOW)
        KWH.place_furniture(root, 1, "kw_furn_lamp", "legacy-place", NOW)
        root["kumar_world"]["home_meta"]["1"].pop("furniture_positions", None)
        room = KWH.home_view(root, 1)["room"]
        self.assertEqual(len(room["furniture"]), 1)
        self.assertEqual(room["furniture"][0]["x"], 22)
