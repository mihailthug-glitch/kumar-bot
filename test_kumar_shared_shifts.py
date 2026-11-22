"""Смены на двоих: склад (общая коробка) и LG (роли подметальщик/конвейер)."""
import random
import unittest

from kumar_warehouse import (WarehouseRoom, WarehouseError, ROOM_REWARD, ROLE_PICK, ROLE_LOAD,
                             PICK_X, PICK_Z, DROP_X, DROP_Z, TRUCK_X, TRUCK_Z)
from kumar_lg_room import (LGRoom, LGRoomError, ROLE_SWEEP, ROLE_CONVEYOR, SWAP_SECONDS,
                           LOAD_SECONDS, LOAD_REWARD, CONVEYOR)


class WarehouseSharedTests(unittest.TestCase):
    def setUp(self):
        self.r = WarehouseRoom()
        self.players = [1, 2]
        self.t = 100.0

    def _go(self, uid, x, z):
        self.t += 10
        self.r.move(uid, x, z, self.t)

    def test_roles_follow_join_order(self):
        self.assertEqual(self.r.role(1, self.players), ROLE_PICK)
        self.assertEqual(self.r.role(2, self.players), ROLE_LOAD)

    def test_one_box_at_a_time_until_loaded_into_truck(self):
        self._go(1, PICK_X, PICK_Z)
        self._go(2, PICK_X, PICK_Z)
        self.assertEqual(self.r.act(1, "take", self.players, self.t)[0], 0)
        self._go(1, DROP_X, DROP_Z)
        reward, _ = self.r.act(1, "put", self.players, self.t)
        self.assertEqual(reward, ROOM_REWARD)
        # коробка на погрузке: новую с приёмки взять нельзя
        self._go(1, PICK_X, PICK_Z)
        with self.assertRaises(WarehouseError):
            self.r.act(1, "take", self.players, self.t)

    def test_loader_pays_180_only_when_truck_is_loaded(self):
        self._go(1, PICK_X, PICK_Z); self.r.act(1, "take", self.players, self.t)
        self._go(1, DROP_X, DROP_Z); self.r.act(1, "put", self.players, self.t)
        self._go(2, DROP_X, DROP_Z); self.assertEqual(self.r.act(2, "take", self.players, self.t)[0], 0)
        self._go(2, TRUCK_X, TRUCK_Z)
        reward, _ = self.r.act(2, "put", self.players, self.t)
        self.assertEqual(reward, ROOM_REWARD)
        self.assertEqual(self.r.box, "pickup")
        self.assertEqual(self.r.count, {1: 1, 2: 1})

    def test_cannot_put_box_you_do_not_hold(self):
        self._go(1, PICK_X, PICK_Z); self.r.act(1, "take", self.players, self.t)
        self._go(2, DROP_X, DROP_Z)
        with self.assertRaises(WarehouseError):
            self.r.act(2, "put", self.players, self.t)

    def test_box_returns_to_shelf_if_holder_leaves(self):
        self._go(1, PICK_X, PICK_Z); self.r.act(1, "take", self.players, self.t)
        self.assertEqual(self.r.box, "carried_pick")
        self.r._sync([2])          # первый игрок (с коробкой) вышел из комнаты
        self.assertEqual(self.r.box, "pickup")
        self.assertEqual(self.r.holder, 0)

    def test_partner_position_is_visible_in_view(self):
        self._go(1, -3.0, 2.0)
        self._go(2, 4.0, 1.0)
        view = self.r.view(1, self.players)
        self.assertEqual(view["partner"]["x"], 4.0)
        self.assertEqual(view["partner"]["role"], ROLE_LOAD)

    def test_teleport_is_rejected(self):
        self._go(1, PICK_X, PICK_Z)
        self.t += 0.5
        with self.assertRaises(WarehouseError):
            self.r.move(1, 10.0, -8.0, self.t)


class LGSharedTests(unittest.TestCase):
    def setUp(self):
        self.lg = LGRoom(random.Random(7))
        self.lg.start([10, 20], 1000.0)

    def test_roles_swap_every_minute(self):
        self.assertEqual(self.lg.role(10, 1000.0), ROLE_SWEEP)
        self.assertEqual(self.lg.role(20, 1000.0), ROLE_CONVEYOR)
        self.assertEqual(self.lg.role(10, 1000.0 + SWAP_SECONDS), ROLE_CONVEYOR)
        self.assertEqual(self.lg.role(20, 1000.0 + SWAP_SECONDS), ROLE_SWEEP)
        self.assertEqual(self.lg.role(10, 1000.0 + 2 * SWAP_SECONDS), ROLE_SWEEP)

    def test_sweeper_cannot_load_and_conveyor_cannot_sweep(self):
        spot = self.lg.spots[0]["id"]
        with self.assertRaises(LGRoomError):
            self.lg.claim(20, spot, 1001.0)           # 20 — конвейер
        with self.assertRaises(LGRoomError):
            self.lg.load_start(10, 1001.0)            # 10 — подметает

    def test_load_takes_five_seconds_and_pays_50(self):
        self.lg.move(20, *CONVEYOR)
        self.lg.load_start(20, 1001.0)
        with self.assertRaises(LGRoomError):
            self.lg.load_done(20, 1002.0)
        self.assertEqual(self.lg.load_done(20, 1001.0 + LOAD_SECONDS), LOAD_REWARD)

    def test_must_stand_at_conveyor_to_load(self):
        self.lg.move(20, 40, 40)
        with self.assertRaises(LGRoomError):
            self.lg.load_start(20, 1001.0)

    def test_sweep_still_works_for_sweeper(self):
        spot = self.lg.spots[0]["id"]
        self.lg.claim(10, spot, 1001.0)
        self.assertEqual(self.lg.scores, {10: 1})


if __name__ == "__main__":
    unittest.main()
