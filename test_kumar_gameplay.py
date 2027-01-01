"""Regression tests use real bot records/rules without contacting providers."""
import asyncio
import hashlib
import hmac
import importlib
import json
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

with patch.dict(os.environ, {'BOT_TOKEN': '123456:test-only-token', 'GEMINI_API_KEY': 'test-only-key'}):
    B = importlib.import_module('bot')
from kumar_gameplay import Gameplay, RuleError, pet_xp
from kumar_webapp import KumarWebApi, RateLimiter, dispatch


def signed(uid=1):
    values = {'user': json.dumps({'id': uid, 'first_name': f'Player {uid}'}), 'auth_date': str(int(time.time()))}
    key = hmac.new(b'WebAppData', B.BOT_TOKEN.encode(), hashlib.sha256).digest()
    values['hash'] = hmac.new(key, '\n'.join(f'{k}={values[k]}' for k in sorted(values)).encode(), hashlib.sha256).hexdigest()
    return 'tma ' + urlencode(values)


class GameplayTests(unittest.TestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY = {}
        self.game = Gameplay(B)
        for u in range(1, 5):
            B.get_user_economy(u, f'Player {u}')['balance'] = 10000

    def clans(self):
        B.create_clan(1, 'Alpha')
        B.create_clan(2, 'Bravo')
        a, d = self.game.clan(1), self.game.clan(2)
        a['balance'] = d['balance'] = 2000
        return a, d

    def test_legacy_pet_and_level_bonus_and_xp_overflow(self):
        e = self.game.econ(1)
        e['pet'] = {'name': 'Legacy', 'level': 1, 'xp': 45, 'hunger': 0}
        p = B._pet_defaults(e)
        self.assertEqual(B._pet_bonus(p), 5)
        B._pet_feed(e)
        self.assertEqual((p['level'], p['xp'], p['name']), (2, 5, 'Legacy'))
        pet_xp(p, 250)
        self.assertEqual((p['level'], p['xp']), (4, 5))
        self.assertGreater(B._pet_bonus(p), 5)
        p['hunger'] = 100
        self.assertEqual(B._pet_bonus(p), 0)

    def test_evolution_and_breed_preserve_progress(self):
        p = B._pet_defaults(self.game.econ(1))
        with self.assertRaises(RuleError): self.game.act(1, 'pet_evolve', {})
        p.update(level=10, xp=24)
        self.game.act(1, 'pet_breed', {'breed': 'fox'})
        self.game.act(1, 'pet_evolve', {})
        self.game.act(1, 'pet_evolve', {})
        with self.assertRaises(RuleError): self.game.act(1, 'pet_evolve', {})
        self.assertEqual((p['level'], p['xp'], p['evolution']), (10, 24, 2))
        self.assertEqual(self.game.view(1)['pet']['name'], p['name'])
        json.dumps(B.LONG_TERM_MEMORY)

    def test_contest_cooldown_and_no_opponent_loss(self):
        before = self.game.econ(2)['balance']
        with patch('kumar_gameplay.random.random', return_value=0):
            self.game.act(1, 'pet_contest', {'target': 2})
        self.assertEqual(self.game.econ(2)['balance'], before)
        self.assertEqual(B._pet_defaults(self.game.econ(1))['wins'], 1)
        with self.assertRaises(RuleError): self.game.act(1, 'pet_contest', {'target': 2})

    def test_war_defense_roles_territory_and_exactly_once_settlement(self):
        a, d = self.clans()
        B.join_clan(3, a['id'])
        point_id, point = next(iter(B._territories().items()))
        point['clan_id'] = d['id']
        with self.assertRaises(RuleError): self.game.act(3, 'clan_attack', {'clan': d['id']})
        ok, msg = B._territory_capture(SimpleNamespace(id=1, first_name='One'), point_id)
        self.assertTrue(ok, msg)
        self.assertEqual(point['clan_id'], d['id'])
        self.assertEqual(a['balance'], 1700)
        war = self.game.data['wars'][0]
        with self.assertRaises(RuleError): self.game.act(3, 'clan_support', {'war': war['id']})
        self.game.act(1, 'clan_role', {'target': 3, 'role': 'fighter'})
        self.game.act(3, 'clan_support', {'war': war['id']})
        self.game.act(2, 'clan_support', {'war': war['id']})
        with self.assertRaises(RuleError): self.game.act(3, 'clan_support', {'war': war['id']})
        war['ends_ts'] = self.game.now - 1
        with patch('kumar_gameplay.random.random', return_value=0): self.game.settle()
        self.assertEqual(point['clan_id'], a['id'])
        self.assertEqual((a['balance'], d['balance']), (1900, 1800))
        self.game.settle()
        self.assertEqual(len(a['history']), 1)
        self.assertTrue(a['history'][0]['won'])
        with self.assertRaises(RuleError): self.game.act(2, 'clan_attack', {'clan': a['id']})

    def test_defender_can_win_and_cancel_refunds(self):
        a, d = self.clans()
        self.game.act(1, 'clan_attack', {'clan': d['id']})
        w = self.game.data['wars'][0]
        w['ends_ts'] = self.game.now - 1
        with patch('kumar_gameplay.random.random', return_value=.999): self.game.settle()
        self.assertEqual(w['winner'], d['id'])
        self.assertFalse(a['history'][0]['won'])
        a['war_ready_ts'] = d['war_ready_ts'] = 0
        self.game.act(1, 'clan_attack', {'clan': d['id']})
        w = self.game.data['wars'][-1]
        w['ends_ts'] = self.game.now - 1
        before = a['balance']
        B.leave_clan(2)
        self.game.settle()
        self.assertEqual(w['status'], 'cancelled')
        self.assertEqual(a['balance'], before + 300)

    def test_contribution_upgrade_and_permissions(self):
        a, _ = self.clans()
        B.join_clan(3, a['id'])
        self.game.act(3, 'clan_donate', {'amount': '200'})
        self.assertEqual(a['contributions']['3'], 200)
        with self.assertRaises(RuleError): self.game.act(3, 'clan_upgrade', {})
        self.game.act(1, 'clan_role', {'target': 3, 'role': 'deputy'})
        self.game.act(3, 'clan_upgrade', {})
        self.assertEqual(a['level'], 2)
        for bad in (-1, True, 1.2, '1e3'):
            with self.assertRaises(RuleError): self.game.act(3, 'clan_donate', {'amount': bad})

    def test_robbery_bounty_balances_and_protection(self):
        self.game.act(3, 'bounty', {'target': 2, 'amount': 500})
        total = sum(self.game.econ(u)['balance'] for u in (1, 2, 3)) + 500
        with patch('kumar_gameplay.random.random', return_value=0):
            self.game.act(1, 'rob', {'target': 2})
        self.assertEqual(self.game.econ(1)['balance'], 11000)
        self.assertEqual(self.game.econ(2)['balance'], 9500)
        self.assertEqual(sum(self.game.econ(u)['balance'] for u in (1, 2, 3)), total)
        with self.assertRaises(RuleError): self.game.act(1, 'rob', {'target': 2})
        with self.assertRaises(RuleError): self.game.act(4, 'rob', {'target': 2})

    def test_robbery_failure_and_alliance_consent(self):
        self.game.act(1, 'alliance', {'target': 2})
        self.assertFalse(self.game.friendly(1, 2))
        with self.assertRaises(RuleError): self.game.act(1, 'alliance_accept', {'target': 2})
        self.game.act(2, 'alliance_accept', {'target': 1})
        with self.assertRaises(RuleError): self.game.act(1, 'rob', {'target': 2})
        with patch('kumar_gameplay.random.random', return_value=.99): self.game.act(1, 'rob', {'target': 3})
        self.assertEqual((self.game.econ(1)['balance'], self.game.econ(3)['balance']), (9900, 10100))

    def test_coop_escrow_refund_and_replay(self):
        self.game.act(1, 'job', {'target': 2})
        with patch('kumar_gameplay.random.random', return_value=0): self.game.act(2, 'job_accept', {'target': 1})
        self.assertEqual((self.game.econ(1)['balance'], self.game.econ(2)['balance']), (10600, 10600))
        with self.assertRaises(RuleError): self.game.act(2, 'job_accept', {'target': 1})
        self.game.act(3, 'job', {'target': 4})
        self.game.data['jobs'][-1]['ends_ts'] = self.game.now - 1
        self.game.settle(); self.game.settle()
        self.assertEqual(self.game.econ(3)['balance'], 10000)

    def test_authenticated_api_and_shared_state(self):
        api = KumarWebApi(B)
        # This regression is independent of holiday grants (tested separately).
        with patch.object(B, 'save_memory_to_storage', new_callable=AsyncMock), patch('kumar_webapp.NY.active', return_value=False):
            status, r = asyncio.run(dispatch(api, RateLimiter(), 'POST', 'gameplay', signed(), {'action': 'pet_breed', 'breed': 'fox'}))
            self.assertTrue(r['ok'], r)
            self.assertEqual(B._pet_defaults(self.game.econ(1))['breed'], 'fox')
            self.assertEqual(r['me']['balance'], 7000)
            status, r = asyncio.run(dispatch(api, RateLimiter(), 'POST', 'gameplay', '', {'action': 'rob', 'target': 2}))
            self.assertEqual(status, 401)
            status, r = asyncio.run(dispatch(api, RateLimiter(), 'POST', 'gameplay', signed(), {'action': 'rob', 'target': 1}))
            self.assertFalse(r['ok'])

    def test_telegram_commands_and_legacy_clan_menu(self):
        self.clans()
        user = SimpleNamespace(id=1, first_name='One')
        message = SimpleNamespace(from_user=user, answer=AsyncMock())
        callback = SimpleNamespace(from_user=user, data='menu:clan', answer=AsyncMock(), message=SimpleNamespace(edit_text=AsyncMock()))
        with patch.object(B, 'save_memory_to_storage', new_callable=AsyncMock), patch.object(B, 'update_chat_meta'):
            asyncio.run(B.menu_callback_handler(callback))
            self.assertIn('Уровень 1', callback.message.edit_text.call_args.args[0])
            asyncio.run(B.cmd_clan(message, SimpleNamespace(args='donate 500')))
            self.assertIn('500', message.answer.call_args.args[0])
            asyncio.run(B.cmd_pet(message, SimpleNamespace(args='breed fox')))
            self.assertEqual(B._pet_defaults(self.game.econ(1))['breed'], 'fox')
            asyncio.run(B.cmd_players(message, SimpleNamespace(args='relation 2 enemy')))
            self.assertEqual(self.game.econ(1)['relations']['2'], 'enemy')

    def test_large_telegram_ids_and_restart_settlement(self):
        large_id = 7800000001
        B.get_user_economy(large_id, 'Large ID')
        self.game.act(1, 'relation', {'target': large_id, 'relation': 'ally'})
        a, d = self.clans()
        self.game.act(1, 'clan_attack', {'clan': d['id']})
        self.game.data['wars'][0]['ends_ts'] = self.game.now - 1
        B.LONG_TERM_MEMORY = json.loads(json.dumps(B.LONG_TERM_MEMORY))
        with patch('kumar_gameplay.random.random', return_value=0): Gameplay(B).settle()
        self.assertTrue(Gameplay(B).clan(1)['history'][0]['won'])

    def test_roulette_api_results(self):
        api = KumarWebApi(B)
        with patch.object(B, 'save_memory_to_storage', new_callable=AsyncMock):
            for roll, color, name in [(0, 'red', 'красное'), (.5, 'black', 'чёрное'), (.99, 'green', 'зелёное')]:
                with patch('kumar_webapp.random.random', return_value=roll):
                    r = asyncio.run(api.act_casino({'id': 1}, {'bet': 10, 'color': color}))
                self.assertTrue(r['won']); self.assertEqual(r['landed'], color); self.assertIn(name, r['msg'])


if __name__ == '__main__':
    unittest.main()
