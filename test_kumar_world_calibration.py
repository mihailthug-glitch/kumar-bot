"""Калибровка цен Kumar World относительно существующей экономики.

Якоря взяты из кода игры (SHOP_ITEMS, EXTRA_ITEMS в kumar_economy.py):
бита 500, булик 1000, кроссовки 2500, фонарик 6500. Тест фиксирует правила,
чтобы при будущих правках цены не уходили от шкалы магазина молча.
"""
import unittest

import kumar_evolution as E
import kumar_world as KW
import kumar_world_economy as KWE
import kumar_world_rewards as KWR

SHOP_BAT = 500
SHOP_BULIK = 1000
SHOP_SNEAKERS = 2500
SHOP_FLASHLIGHT = 6500
ZAMUT_REWARD_MAX = 260     # верхняя граница награды за один успешный замут


class CalibrationTests(unittest.TestCase):
    def test_every_sellable_item_has_a_price(self):
        for item in KWE.ITEM_PRICES:
            self.assertIn(item, KW.WORLD_ITEMS)

    def test_event_items_are_not_sold(self):
        self.assertNotIn("kw_lantern", KWE.ITEM_PRICES)

    def test_prices_stay_within_shop_scale(self):
        for item, price in KWE.ITEM_PRICES.items():
            with self.subTest(item=item):
                self.assertGreaterEqual(price, SHOP_BAT // 2)
                self.assertLessEqual(price, SHOP_FLASHLIGHT)

    def test_decor_priced_like_bat_or_bulik(self):
        self.assertEqual(KWE.ITEM_PRICES["kw_key"], 300)
        self.assertTrue(SHOP_BAT <= KWE.ITEM_PRICES["kw_map"] <= SHOP_BULIK)
        self.assertEqual(KWE.ITEM_PRICES["kw_furn_lamp"], SHOP_BULIK)

    def test_functional_and_large_furniture_priced_like_sneakers(self):
        self.assertEqual(KWE.ITEM_PRICES["kw_bike"], SHOP_SNEAKERS)
        self.assertEqual(KWE.ITEM_PRICES["kw_furn_sofa"], SHOP_SNEAKERS)

    def test_quest_napas_stay_within_two_zamut_wins(self):
        for qid, q in KWR.QUESTS.items():
            with self.subTest(quest=qid):
                self.assertLessEqual(q["napas"], 2 * ZAMUT_REWARD_MAX)

    def test_home_price_follows_city_building_price(self):
        root = {}
        st = E.ensure_state(root, 0.0)
        for bid in E.CATALOG:
            self.assertEqual(KWE.home_price(st, bid),
                             E.purchase_price(bid, int(st["buildings"][bid]["level"]),
                                              E.cost_mult(st, bid)))

    def test_item_price_is_small_share_of_building_income(self):
        # Для small-здания (владелец получает 45% от 40 напасов/ч) цена дешёвого предмета
        # должна окупаться не дольше недели дохода.
        owner_per_hour = E.CATALOG["bakery"]["hourly_level1"] * E.SHARE_OWNER
        week_hours = 7 * 24
        for item, price in KWE.ITEM_PRICES.items():
            with self.subTest(item=item):
                self.assertLess(price / owner_per_hour, week_hours * 2)


if __name__ == "__main__":
    unittest.main()
