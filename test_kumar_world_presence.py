"""Kumar World multiplayer, ядро: присутствие, проверка перемещения, переподключение, интерполяция."""
import unittest

import kumar_world_presence as P

PLACES = {"park": (500.0, 420.0), "bank": (200.0, 150.0)}


def world():
    w = P.World(PLACES)
    return w


class ConnectTests(unittest.TestCase):
    def test_connect_spawns_at_first_place_and_marks_online(self):
        w = world()
        p = w.connect(1, now=0.0)
        self.assertTrue(p.online)
        self.assertEqual(w.online_count(), 1)

    def test_disconnect_then_reconnect_keeps_position(self):
        w = world()
        w.connect(1, now=0.0)
        w.move(1, 520.0, 420.0, now=1.0)
        pos = w.authoritative(1)
        w.disconnect(1, now=2.0)
        self.assertEqual(w.online_count(), 0)
        w.connect(1, now=5.0)
        self.assertEqual(w.authoritative(1), pos)

    def test_offline_player_expires_after_ttl(self):
        w = world()
        w.connect(1, now=0.0)
        w.disconnect(1, now=0.0)
        self.assertEqual(w.expire(now=P.PRESENCE_TTL - 1), [])
        self.assertEqual(w.expire(now=P.PRESENCE_TTL + 1), [1])
        self.assertNotIn(1, w.players)


class MovementTests(unittest.TestCase):
    def test_legal_move_on_road_accepted(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        w.move(1, 540.0, 420.0, now=1.0)
        self.assertEqual(w.authoritative(1), (540.0, 420.0))

    def test_teleport_is_clamped_by_speed_not_accepted_as_sent(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        w.move(1, 900.0, 420.0, now=1.0)  # 400 px за 1 с, быстрее допустимого
        x, y = w.authoritative(1)
        self.assertLess(x, 900.0)
        self.assertLessEqual(x - 500.0, P.MAX_SPEED * 1.0 * P.SPEED_SLACK + 1e-6)

    def test_diagonal_road_is_walkable(self):
        w = world()
        w.connect(1, now=0.0, spawn=(160.0, 400.0))   # точка на диагональной дороге (120,0)-(200,800)
        w.move(1, 161.0, 400.0, now=1.0)
        self.assertEqual(w.authoritative(1), (161.0, 400.0))

    def test_bike_allows_faster_movement(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        w.move(1, 600.0, 420.0, now=1.0, bike=True)
        self.assertEqual(w.authoritative(1), (600.0, 420.0))

    def test_player_can_leave_building_spawn_via_access_path(self):
        w = world()
        w.connect(1, now=0.0, spawn=(200.0, 150.0))
        # Для тестовой геометрии bank (200,150) ближайшая дорога — диагональная.
        w.move(1, 135.0, 150.0, now=1.0)
        self.assertEqual(w.authoritative(1), (135.0, 150.0))

    def test_path_cannot_cut_across_unwalkable_block_between_roads(self):
        w = world()
        # Обе точки находятся на вертикальных дорогах, но между ними — квартал.
        w.connect(1, now=0.0, spawn=(500.0, 100.0))
        with self.assertRaisesRegex(P.MoveRejected, "Маршрут перекрыт"):
            w.move(1, 120.0, 100.0, now=10.0)
        self.assertEqual(w.authoritative(1), (500.0, 100.0))

    def test_point_off_walkable_zone_rejected(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        with self.assertRaisesRegex(P.MoveRejected, "нельзя пройти"):
            w.move(1, 300.0, 100.0, now=10.0)  # далеко от дорог и зданий (x=300 между дорогами)
        self.assertEqual(w.authoritative(1), (500.0, 420.0))

    def test_out_of_map_and_bad_numbers_rejected(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        for tx, ty in ((-5, 420), (1500, 420), ("abc", 1), (float("nan"), 1), (None, 1)):
            with self.subTest(tx=tx, ty=ty), self.assertRaises(P.MoveRejected):
                w.move(1, tx, ty, now=10.0)

    def test_too_frequent_moves_rejected(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        with self.assertRaisesRegex(P.MoveRejected, "Слишком часто"):
            w.move(1, 510.0, 420.0, now=0.05)

    def test_move_of_offline_player_rejected(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        w.disconnect(1, now=0.5)
        with self.assertRaisesRegex(P.MoveRejected, "не в сети"):
            w.move(1, 510.0, 420.0, now=1.0)


class VisibilityTests(unittest.TestCase):
    def test_nearby_only_within_radius_and_online(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        w.connect(2, now=0.0, spawn=(550.0, 420.0))   # близко
        w.connect(3, now=0.0, spawn=(900.0, 420.0))   # далеко
        w.connect(4, now=0.0, spawn=(510.0, 420.0))
        w.disconnect(4, now=0.5)                       # близко, но оффлайн
        near = [r["uid"] for r in w.nearby(1)]
        self.assertEqual(near, [2])

    def test_interact_needs_radius(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        self.assertTrue(w.can_interact(1, 520.0, 420.0))
        self.assertFalse(w.can_interact(1, 700.0, 420.0))


class InterpolationTests(unittest.TestCase):
    def test_sample_interpolates_between_snapshots(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        w.move(1, 520.0, 420.0, now=1.0)   # снимок (1.0, 520)
        mid = w.sample(1, 0.5)            # между (0.0, 500) и (1.0, 520)
        self.assertAlmostEqual(mid[0], 510.0, places=6)
        self.assertEqual(w.sample(1, 99.0), (520.0, 420.0))
        self.assertEqual(w.sample(1, -5.0), (500.0, 420.0))

    def test_snapshot_buffer_is_bounded(self):
        w = world()
        w.connect(1, now=0.0, spawn=(500.0, 420.0))
        t = 0.0
        for i in range(P.SNAPSHOT_KEEP + 10):
            t += 1.0
            w.move(1, 500.0 + (i % 2), 420.0, now=t)
        self.assertLessEqual(len(w.players[1].snaps), P.SNAPSHOT_KEEP)


class PersistenceIsolationTests(unittest.TestCase):
    def test_presence_module_has_no_storage_dependencies(self):
        import inspect
        src = inspect.getsource(P)
        for forbidden in ("asyncpg", "upstash", "get_global_data", "save_memory", "kumar_tx"):
            self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main()


class BuildingCollisionTests(unittest.TestCase):
    def test_building_body_blocks_player_but_door_corridor_is_open(self):
        obstacle = {"id": "school", "x": 300, "y": 330, "half_w": 25,
                    "half_h": 25, "door_x": 300, "door_y": 420}
        w = P.World({"school": (300.0, 330.0)}, [obstacle])
        self.assertTrue(w.walkable(300.0, 330.0))  # центр/дверной коридор доступен
        self.assertFalse(w.walkable(320.0, 330.0))  # корпус здания — стена
        self.assertTrue(w.walkable(300.0, 390.0))  # путь от двери к улице

    def test_player_cannot_walk_through_building_wall(self):
        obstacle = {"id": "school", "x": 300, "y": 330, "half_w": 25,
                    "half_h": 25, "door_x": 300, "door_y": 420}
        w = P.World({"school": (300.0, 330.0)}, [obstacle])
        w.connect(7, now=0.0, spawn=(300.0, 330.0))
        with self.assertRaisesRegex(P.MoveRejected, "Маршрут перекрыт"):
            w.move(7, 320.0, 330.0, now=1.0)
        self.assertEqual(w.authoritative(7), (300.0, 330.0))

    def test_player_can_walk_through_building_doorway(self):
        obstacle = {"id": "school", "x": 300, "y": 330, "half_w": 25,
                    "half_h": 25, "door_x": 300, "door_y": 420}
        w = P.World({"school": (300.0, 330.0)}, [obstacle])
        w.connect(7, now=0.0, spawn=(300.0, 330.0))
        w.move(7, 300.0, 370.0, now=1.0)
        self.assertEqual(w.authoritative(7), (300.0, 370.0))

    def test_city_obstacles_skip_buildings_overlapping_main_roads(self):
        catalog = {
            "intersection": {"x": 500, "y": 420, "tier": "central"},
            "school": {"x": 300, "y": 330, "tier": "medium"},
        }
        colliders = P.city_obstacles(catalog)
        self.assertEqual([x["id"] for x in colliders], ["school"])
