import unittest

import kumar_evolution as E
import kumar_city_life as CL

NOW = 40 * CL.DAY + 1000.0


def fresh():
    root = {}
    st = E.ensure_state(root, NOW)
    st["buildings"]["park"]["investors"] = {"777": 10}
    st["buildings"]["school"]["owner_id"] = "888"
    return st


def name_of(uid):
    return f"player{uid}"


class StageTests(unittest.TestCase):
    def test_thresholds_1_3_5_10(self):
        cases = {0: "ruined", 1: "s1", 2: "s1", 3: "s3", 4: "s3",
                 5: "s5", 9: "s5", 10: "s10"}
        for lvl, stage in cases.items():
            self.assertEqual(CL.stage_of(lvl), stage, lvl)

    def test_view_map_covers_every_building_with_stage(self):
        st = fresh()
        st["buildings"]["park"]["level"] = 3
        st["buildings"]["bank"]["level"] = 10
        m = CL.view(st, NOW, 777, name_of)["map"]
        self.assertEqual({b["id"] for b in m["buildings"]}, set(E.CATALOG))
        by = {b["id"]: b for b in m["buildings"]}
        self.assertEqual(by["park"]["stage"], "s3")
        self.assertEqual(by["bank"]["stage"], "s10")
        self.assertEqual(by["mayor"]["stage"], "ruined")


class FeaturedTests(unittest.TestCase):
    def test_featured_building_after_vote_resolves(self):
        st = fresh()
        p = CL.period(NOW)
        opt = next(o["id"] for o in CL.vote_options(st, p) if o["id"].startswith("b:"))
        CL.cast_vote(st, 777, opt, NOW)
        later = (p + 1) * CL.VOTE_PERIOD + 10
        CL.resolve(st, later)
        m = CL.view(st, later, 777, name_of)["map"]
        bid = opt.split(":", 1)[1]
        self.assertEqual(m["featured"], bid)
        self.assertEqual([b["id"] for b in m["buildings"] if b["featured"]], [bid])


class CharacterTests(unittest.TestCase):
    def test_lines_are_deterministic_and_from_pool(self):
        for cid, ch in CL._CHAR_BY_ID.items():
            for kind, pool in ch["lines"].items():
                for key in range(30):
                    a = CL.char_line(cid, kind, key)
                    self.assertEqual(a, CL.char_line(cid, kind, key))
                    self.assertIn(a, pool)

    def test_lines_vary_across_keys(self):
        seen = {CL.char_line("valya", "event", w) for w in range(40)}
        self.assertGreaterEqual(len(seen), 2)

    def test_view_characters_shape(self):
        c = CL.view(fresh(), NOW, 777, name_of)["characters"]
        self.assertEqual([x["id"] for x in c], ["valya", "brigadir"])
        for x in c:
            self.assertTrue(x["line"])
            self.assertTrue(x["place_name"])

    def test_road_repair_week_switches_brigadier_to_repair(self):
        st = fresh()
        E.set_event_plan(st, "road_repair", int(NOW // E.WEEK), NOW)
        c = {x["id"]: x for x in CL.view(st, NOW, 777, name_of)["characters"]}
        self.assertEqual(c["brigadir"]["kind"], "repair")
        self.assertEqual(c["valya"]["kind"], "event")


class WeatherTests(unittest.TestCase):
    def test_same_day_same_weather(self):
        self.assertEqual(CL.weather(NOW)["kind"], CL.weather(NOW + 100)["kind"])

    def test_both_kinds_appear_and_are_deterministic(self):
        kinds = [CL.weather(d * CL.DAY + 1)["kind"] for d in range(200)]
        self.assertEqual(set(kinds), {"rain", "sun"})
        self.assertEqual(kinds, [CL.weather(d * CL.DAY + 1)["kind"] for d in range(200)])

    def test_rain_share_is_roughly_configured(self):
        rain = sum(CL.weather(d * CL.DAY + 1)["kind"] == "rain" for d in range(400))
        self.assertTrue(0.2 < rain / 400 < 0.5, rain)

    def test_view_has_weather(self):
        w = CL.view(fresh(), NOW, 777, name_of)["weather"]
        self.assertIn(w["kind"], {"rain", "sun"})
        self.assertTrue(w["title"])


class WorldTickTests(unittest.TestCase):
    def test_event_news_once_per_week(self):
        st = fresh()
        self.assertEqual(CL.world_tick(st, NOW), [])          # первый запуск молчит
        later = NOW + E.WEEK
        news = CL.world_tick(st, later)
        self.assertEqual(len(news), 1)
        tid = E.current_event(later, st)["template"]["id"]
        expected = "Бригадир" if tid == "road_repair" else "Баба Валя"
        self.assertIn(expected, news[0])
        self.assertEqual(CL.world_tick(st, later), [])

    def test_level_up_news_once(self):
        st = fresh()
        CL.world_tick(st, NOW)                                 # базовая линия уровня
        base = E.city_level(st)
        for bid in E.MANDATORY:
            st["buildings"][bid]["level"] = base + 1
        news = CL.world_tick(st, NOW)
        self.assertEqual(len(news), 1)
        self.assertIn(f"уровня {base + 1}", news[0])
        self.assertEqual(CL.world_tick(st, NOW), [])


class EconomyUntouchedTests(unittest.TestCase):
    def test_view_and_ticks_do_not_change_money(self):
        st = fresh()
        st["treasury"] = 1234

        def snap():
            return (st["treasury"], len(st["treasury_log"]),
                    st["buildings"]["park"]["progress"],
                    dict(st["buildings"]["park"]["investors"]))

        before = snap()
        CL.view(st, NOW, 777, name_of)
        CL.world_tick(st, NOW + E.WEEK)
        CL.world_tick(st, NOW + 2 * E.WEEK)
        self.assertEqual(before, snap())


if __name__ == "__main__":
    unittest.main()
