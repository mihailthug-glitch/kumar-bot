"""Kumar 2.0: profile read path and privacy regressions, without real accounts."""
import asyncio
import unittest
from unittest.mock import patch, AsyncMock
from pathlib import Path
import kumar_webapp as webapp


class FakeBot:
    def __init__(self):
        self.economy = {1: {"privacy": {"profile_public": True, "show_stats": False, "show_achievements": False}, "items": ["bike"], "zamuts_done": 21, "duels_won": 3}}

    def get_user_economy(self, uid):
        return self.economy[uid]

    def get_clan(self, _):
        return None

    def is_admin(self, uid):
        return uid == 9


class MiniAppProfileTests(unittest.TestCase):
    def check_profile(self, viewer, hidden=False):
        api = webapp.KumarWebApi(FakeBot())
        with patch('kumar_identity.ensure_social_profile'), patch('kumar_identity.public_user', return_value={"id": 1, "hidden": hidden}), patch('kumar_identity.ensure_privacy'), patch('kumar_graph.relation_summary', return_value={}), patch.object(webapp.KM, 'stats_summary', return_value={"games": 1}) as stats, patch.object(webapp.SL, 'view', return_value={"stats": {}}), patch.object(webapp.KM, 'achievements', return_value=[]), patch.object(webapp.SL, 'achievements', return_value=[]):
            profile = asyncio.run(api.get_profile({'id': viewer}, {'target': '1'}))['profile']
            return profile, stats.call_count

    def test_stranger_cannot_read_extended_private_statistics(self):
        profile, calls = self.check_profile(2)
        self.assertEqual(calls, 0)
        for key in ('games', 'slots', 'items_count', 'zamuts_done', 'duels_won', 'achievements', 'privacy'):
            self.assertNotIn(key, profile)

    def test_self_and_admin_can_read_statistics(self):
        for viewer in (1, 9):
            with self.subTest(viewer=viewer):
                profile, calls = self.check_profile(viewer)
                self.assertEqual(calls, 1)
                self.assertEqual(profile['zamuts_done'], 21)
                self.assertIn('privacy', profile)

    def test_hidden_profile_does_not_load_game_statistics(self):
        profile, calls = self.check_profile(2, True)
        self.assertTrue(profile['hidden'])
        self.assertEqual(calls, 0)
        self.assertNotIn('games', profile)

    def test_preview_dispatch_never_touches_production_economy(self):
        class PreviewBot:
            OWNER_TELEGRAM_ID=99
            BOT_TOKEN="fixture"
            def get_user_economy(self,uid):raise AssertionError("real economy touched")
            def accrue_kebab_shops(self):raise AssertionError("real accrual touched")
        api=webapp.KumarWebApi(PreviewBot())
        with patch("kumar_webapp.validate_init_data",return_value={"id":99}),patch("kumar_newyear_preview.handle",return_value={"me":{"preview":True}}):
            status,result=asyncio.run(webapp.dispatch(api,webapp.RateLimiter(),"POST","newyear_preview","tma fixture",{"action":"me"}))
            self.assertEqual(status,200)
            self.assertTrue(result["me"]["preview"])

    def test_ultra_agent_execution_requires_explicit_confirmation(self):
        api=webapp.KumarWebApi(FakeBot())
        with patch("kumar_ultra_agent.AGENT.execute",new=AsyncMock(return_value={"state":"done"})) as execute:
            with self.assertRaises(webapp.ApiError):
                asyncio.run(api.act_ultra_agent({"id":1},{"action":"execute","plan_id":"fake"}))
            execute.assert_not_awaited()
            result=asyncio.run(api.act_ultra_agent({"id":1},{"action":"execute","plan_id":"fake","confirm":True}))
            self.assertEqual(result["agent"]["state"],"done")
            execute.assert_awaited_once()

    def test_markup_has_one_game_launcher_and_five_navigation_items(self):
        html = Path(__file__).with_name('kumar_app.html').read_text(encoding='utf-8')
        self.assertIn('data-kumar-build="2.0"', html)
        self.assertIn('district:viewDistrictHub', html)
        self.assertIn('player:viewPlayer', html)
        self.assertIn("api('profile',{_view:true,target:id})", html)
        self.assertIn("api('search',{_view:true,q:q||''})", html)
        self.assertNotIn('<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/', html)


if __name__ == '__main__':
    unittest.main()
