import unittest
import kumar_clan_brand as brand

class ClanBrandTests(unittest.TestCase):
    def setUp(self):
        self.clan={"id":"abc","name":"Район","emoji":"🏴","owner_id":1,"members":[1,2],"description":"Привет"}
        self.root={"clans":{"abc":self.clan}}
    def test_selected_brand_and_same_member_badge(self):
        self.assertEqual(brand.badge(self.clan)["emoji"],"🏴")
        badge=brand.update(self.clan,1,"dragon","Наша команда")
        self.assertEqual(badge["emoji"],"🐉")
        self.assertEqual(brand.member_badge(self.root,2,{"clan_id":"abc"}),badge)
        self.assertIsNone(brand.member_badge(self.root,3,{"clan_id":"abc"}))
        self.assertEqual(brand.description(self.clan),"Наша команда")
    def test_only_boss_and_approved_emblem(self):
        for uid,key,desc in [(2,"dragon","bad"),(1,"../external","bad"),(1,"dragon","x"*161)]:
            with self.assertRaises(ValueError):brand.update(self.clan,uid,key,desc)
        self.assertNotIn("brand_emblem",self.clan)
        self.assertEqual(self.clan["description"],"Привет")
