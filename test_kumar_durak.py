"""Юнит-тесты логики дурака на 2–4 игрока (без Telegram и HTTP)."""
import random
import unittest

import kumar_durak as DU
from kumar_durak import DurakError, DurakMatch


def make(n=2, *, deck=36, transfer=False, cheat=False, stake=None, seed=1):
    seats = {s: 100 + s for s in range(n)}
    return DurakMatch(seats, deck_size=deck, transfer=transfer, cheat=cheat,
                      stake=stake, rng=random.Random(seed), now=lambda: 1000.0)


def arrange(m, hands, *, trump="S", deck=("2D", "3D"), attacker=0):
    """Ставит партию в заданное состояние: руки, колода, козырь, атакующий."""
    m.status = "active"
    m.trump = trump
    m.trump_card = deck[-1] if deck else None
    m.hands = {s: list(hands.get(s, [])) for s in range(m.n)}
    m.deck = list(deck)
    m.table, m.discard, m.passed, m.reveal = [], [], set(), None
    m.phase = "attack"
    m.winner, m.winners, m.durak = None, [], None
    m.attacker = attacker
    m.defender = m._next_active(attacker)
    m.bout_cap = min(DU.MAX_ATTACKS, len(m.hands[m.defender]))


def cards_total(m):
    table = m._table_cards()
    return len(m.deck) + sum(len(h) for h in m.hands.values()) + len(table) + len(m.discard)


class DeckTests(unittest.TestCase):
    def test_deck_sizes_and_ranks(self):
        self.assertEqual(len(DU.build_deck(24)), 24)
        self.assertEqual(len(DU.build_deck(36)), 36)
        self.assertEqual(len(DU.build_deck(52)), 52)
        self.assertNotIn("8H", DU.build_deck(24))
        self.assertIn("9H", DU.build_deck(24))

    def test_wrong_deck_size_rejected(self):
        with self.assertRaises(DurakError):
            DU.normalize_deck(30)

    def test_deal_for_two_to_four_players(self):
        for n in (2, 3, 4):
            m = make(n, deck=36)
            m.begin()
            for s in range(n):
                self.assertEqual(len(m.hands[s]), DU.HAND_SIZE)
            self.assertEqual(len(m.deck), 36 - DU.HAND_SIZE * n)
            self.assertEqual(cards_total(m), 36)
            self.assertEqual(m.trump, m.trump_card[-1])

    def test_too_few_or_too_many_players_rejected(self):
        with self.assertRaises(DurakError):
            DurakMatch({0: 1}, rng=random.Random(1))
        with self.assertRaises(DurakError):
            DurakMatch({s: 10 + s for s in range(5)}, rng=random.Random(1))

    def test_bot_only_in_two_seat_match(self):
        with self.assertRaises(DurakError):
            DurakMatch({0: 1, 1: "bot", 2: 3}, rng=random.Random(1))


class RuleTests(unittest.TestCase):
    def test_beats_by_suit_and_trump(self):
        self.assertTrue(DU.beats("9H", "6H", "S"))
        self.assertFalse(DU.beats("5H", "6H", "S"))
        self.assertTrue(DU.beats("6S", "AH", "S"))
        self.assertFalse(DU.beats("AH", "6S", "S"))

    def test_wrong_defense_rejected(self):
        m = make(2)
        arrange(m, {0: ["6H", "7C"], 1: ["5H", "9D"]})
        m.act(0, {"type": "attack", "card": "6H"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "defend", "card": "5H"})

    def test_attack_rank_must_match_table(self):
        m = make(2)
        arrange(m, {0: ["6H", "7C"], 1: ["9H"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "9H"})
        with self.assertRaises(DurakError):          # ранга 7 на столе нет
            m.act(0, {"type": "attack", "card": "7C"})

    def test_pass_only_when_everything_is_beaten(self):
        m = make(2)
        arrange(m, {0: ["6H", "7C"], 1: ["9H", "2C"]})
        m.act(0, {"type": "attack", "card": "6H"})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "pass"})

    def test_bout_ends_automatically_when_attacker_has_nothing(self):
        m = make(2)
        arrange(m, {0: ["6H"], 1: ["7H", "2C"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        self.assertEqual(sorted(m.discard), ["6H", "7H"])
        self.assertEqual(m.table, [])

    def test_take_puts_table_to_defender_and_attacker_leads_again(self):
        m = make(2)
        arrange(m, {0: ["6H", "7C"], 1: ["2C"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "take"})
        self.assertEqual(m.attacker, 0)
        self.assertEqual(m.defender, 1)
        self.assertIn("6H", m.hands[1])

    def test_attack_limit_is_defender_hand_size(self):
        m = make(2)
        arrange(m, {0: ["6H", "6C", "6D", "6S"], 1: ["7H", "2C"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "take"})
        m.bout_cap = 1
        m.act(0, {"type": "attack", "card": "6C"})   # одна пара на столе, лимит 1
        with self.assertRaises(DurakError):
            m.act(0, {"type": "attack", "card": "6D"})

    def test_turn_order_enforced(self):
        m = make(2)
        arrange(m, {0: ["6H"], 1: ["7H"]})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "attack", "card": "7H"})


class MultiplayerTests(unittest.TestCase):
    def test_other_players_join_in_clockwise_order_and_pass_ends_bout(self):
        # 3 игрока: атакует 0, защищается 1, подкидывает 2
        m = make(3)
        arrange(m, {0: ["6H", "8C"], 1: ["7H", "9D"], 2: ["6D", "2C"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        # у 0 больше нечем подкинуть (8C не подходит) — он сам выходит из хода
        self.assertIn(0, m.passed)
        self.assertEqual(m._actor(), 2)
        m.act(2, {"type": "attack", "card": "6D"})
        m.act(1, {"type": "defend", "card": "9D"})
        # 2 не может подкинуть 2C (ранга 2 на столе нет) — выходит, стол уходит в бито
        self.assertEqual(sorted(m.discard), ["6D", "6H", "7H", "9D"])
        self.assertEqual(m.attacker, 2)                       # защищавший вышел из игры: ходит следующий
        self.assertEqual(m.defender, 0)

    def test_defender_takes_next_player_leads(self):
        m = make(3)
        arrange(m, {0: ["8C", "AC"], 1: ["7C"], 2: ["KS"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "8C"})
        m.act(1, {"type": "take"})
        self.assertEqual(m.attacker, 2)                       # после взявшего ходит следующий
        self.assertEqual(m.defender, 0)
        self.assertIn("8C", m.hands[1])

    def test_everyone_can_join_while_defender_has_cards(self):
        m = make(4)
        arrange(m, {0: ["6H", "6C"], 1: ["7H", "2C"], 2: ["6D", "3C"], 3: ["6S", "4C"]},
                deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        m.act(0, {"type": "attack", "card": "6C"})
        m.act(1, {"type": "take"})                            # 1 не побил 6C — берёт всё
        self.assertIn("6C", m.hands[1])
        self.assertIn("6H", m.hands[1])

    def test_transfer_passes_defence_to_next_player(self):
        m = make(3, transfer=True)
        arrange(m, {0: ["9H", "6D"], 1: ["9D", "2C"], 2: ["KC", "QC"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "9H"})
        m.act(1, {"type": "transfer", "card": "9D"})
        self.assertEqual(m.attacker, 1)
        self.assertEqual(m.defender, 2)
        self.assertEqual(m.phase, "defend")

    def test_transfer_blocked_when_next_player_cannot_cover(self):
        m = make(3, transfer=True)
        arrange(m, {0: ["9H"], 1: ["9D", "2C"], 2: ["KC"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "9H"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "9D"})

    def test_game_ends_with_one_card_holder_as_durak(self):
        m = make(3)
        arrange(m, {0: ["6H"], 1: ["7H"], 2: ["2C"]}, deck=[])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        self.assertEqual(m.status, "finished")
        self.assertEqual(m.winner, "over")
        self.assertEqual(m.durak, 2)
        self.assertEqual(sorted(m.winners), [0, 1])

    def test_all_out_at_once_is_draw(self):
        m = make(2)
        arrange(m, {0: ["6H"], 1: ["7H"]}, deck=[])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        self.assertEqual(m.winner, "draw")
        self.assertEqual(m.outcome(0), "refund")


class StallTests(unittest.TestCase):
    def test_window_closes_when_nobody_can_move(self):
        # защищающийся подложил неправильную карту рубашкой и остался без карт: ходить некому
        m = make(2, cheat=True)
        arrange(m, {0: ["6H"], 1: ["2C"]}, deck=[])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "2C", "fd": True})
        self.assertEqual(m.status, "finished")
        self.assertEqual(m.winner, "draw")
        self.assertIsNone(m.reveal)


class TransferTests(unittest.TestCase):
    def test_transfer_disabled_by_default(self):
        m = make(2)
        arrange(m, {0: ["9H", "6D", "7D"], 1: ["9D", "2C"]})
        m.act(0, {"type": "attack", "card": "9H"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "9D"})

    def test_transfer_same_rank_swaps_roles(self):
        m = make(2, transfer=True)
        arrange(m, {0: ["9H", "6D", "7D"], 1: ["9D", "2C"]})
        m.act(0, {"type": "attack", "card": "9H"})
        m.act(1, {"type": "transfer", "card": "9D"})
        self.assertEqual(m.attacker, 1)
        self.assertEqual(m.defender, 0)

    def test_transfer_needs_matching_rank(self):
        m = make(2, transfer=True)
        arrange(m, {0: ["9H", "6D", "7D"], 1: ["8D", "2C"]})
        m.act(0, {"type": "attack", "card": "9H"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "8D"})

    def test_transfer_blocked_after_a_defense(self):
        m = make(2, transfer=True)
        arrange(m, {0: ["9H", "9C", "6D", "7D"], 1: ["9D", "10H", "2C"]})
        m.act(0, {"type": "attack", "card": "9H"})
        m.act(1, {"type": "defend", "card": "10H"})
        m.act(0, {"type": "attack", "card": "9C"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "9D"})


class CheatTests(unittest.TestCase):
    def test_cheat_off_rejects_face_down_card(self):
        m = make(2)
        arrange(m, {0: ["6H", "KD"], 1: ["7H", "2C"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "attack", "card": "KD", "fd": True})

    def test_face_down_must_be_illegal_and_hidden_from_opponent(self):
        m = make(2, cheat=True)
        arrange(m, {0: ["6H", "KD"], 1: ["7H", "2C"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        m.act(0, {"type": "attack", "card": "KD", "fd": True})
        self.assertIsNone(m.view(1)["table"][1]["att"]["card"])        # соперник не видит
        self.assertEqual(m.view(0)["table"][1]["att"]["card"], "KD")   # свою видит

    def test_legal_card_cannot_be_played_face_down(self):
        m = make(2, cheat=True)
        arrange(m, {0: ["6H", "7C"], 1: ["7H", "2C"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "attack", "card": "7C", "fd": True})

    def test_cheat_once_per_game(self):
        m = make(2, cheat=True)
        arrange(m, {0: ["6H", "KD", "QD"], 1: ["7H", "AH", "2C"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        m.act(0, {"type": "attack", "card": "KD", "fd": True})
        m.act(1, {"type": "take"})
        self.assertTrue(m.cheat_used[0])
        self.assertFalse(m.view(0)["cheat_ok"])

    def test_any_other_player_can_catch_and_cheater_takes_table(self):
        m = make(3, cheat=True)
        arrange(m, {0: ["6H", "KD", "3C"], 1: ["7H", "2C"], 2: ["8C"]}, deck=["2D", "3D"])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        m.act(0, {"type": "attack", "card": "KD", "fd": True})
        self.assertTrue(m.view(2)["can_accuse"])
        self.assertFalse(m.view(0)["can_accuse"])
        m.act(2, {"type": "accuse"})
        self.assertIn("KD", m.hands[0])
        self.assertEqual(m.table, [])
        self.assertEqual(m.attacker, 2)

    def test_window_closes_after_next_move(self):
        m = make(2, cheat=True)
        arrange(m, {0: ["6H", "KD"], 1: ["7H", "AD"]})
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        m.act(0, {"type": "attack", "card": "KD", "fd": True})
        m.act(1, {"type": "defend", "card": "AD"})      # честный ответ закрывает окно
        self.assertIsNone(m.reveal)
        with self.assertRaises(DurakError):
            m.act(0, {"type": "accuse"})


class EmoteTests(unittest.TestCase):
    def test_emotes_validated_and_rate_limited(self):
        m = make(2)
        m.emote(0, "laugh", now=10.0)
        with self.assertRaises(DurakError):
            m.emote(0, "laugh", now=11.0)
        m.emote(0, "heart", now=13.0)
        with self.assertRaises(DurakError):
            m.emote(0, "<script>", now=20.0)

    def test_chat_keeps_last_messages_only(self):
        m = make(2)
        for i in range(DU.CHAT_KEEP + 5):
            m.emote(0, "laugh", now=100.0 + i * 10)
        self.assertEqual(len(m.chat), DU.CHAT_KEEP)


class StakeTests(unittest.TestCase):
    def test_stake_limits(self):
        with self.assertRaises(DurakError):
            DU.normalize_stake({"currency": "napas", "amount": 1})
        with self.assertRaises(DurakError):
            DU.normalize_stake({"currency": "stars", "amount": 5000})
        self.assertIsNone(DU.normalize_stake(None))

    def test_payout_takes_fee_from_whole_pot(self):
        self.assertEqual(DU.payout(100), 190)
        self.assertEqual(DU.pot_payout(100, 3), 285)

    def test_settlement_two_players_win(self):
        m = make(2, stake={"currency": "napas", "amount": 100})
        m.winner, m.winners, m.durak = "over", [0], 1
        self.assertEqual(m.settlement(), {0: 190})

    def test_settlement_three_players_split_pot(self):
        m = make(3, stake={"currency": "napas", "amount": 100})
        m.winner, m.winners, m.durak = "over", [0, 2], 1
        got = m.settlement()
        self.assertEqual(sum(got.values()), 285)
        self.assertEqual(got, {0: 143, 2: 142})

    def test_settlement_draw_refunds_everyone(self):
        m = make(4, stake={"currency": "napas", "amount": 50})
        m.winner, m.winners, m.durak = "draw", [], None
        self.assertEqual(m.settlement(), {0: 50, 1: 50, 2: 50, 3: 50})

    def test_outcomes(self):
        m = make(3)
        m.winner, m.winners, m.durak = "over", [0, 2], 1
        self.assertEqual([m.outcome(s) for s in range(3)], ["win", "lose", "win"])

    def test_stars_wait_for_all_humans_then_begin(self):
        m = make(3, stake={"currency": "stars", "amount": 10})
        self.assertEqual(m.status, "await_pay")
        self.assertTrue(m.mark_paid(0, "c0"))
        self.assertTrue(m.mark_paid(1, "c1"))
        self.assertFalse(m.mark_paid(1, "c1"))            # тот же charge дважды
        self.assertTrue(DU.try_begin(m) is False)
        self.assertTrue(m.mark_paid(2, "c2"))
        self.assertTrue(DU.try_begin(m))
        self.assertEqual(m.status, "active")

    def test_cancel_returns_paid_human_seats_only(self):
        m = make(3, stake={"currency": "stars", "amount": 10})
        m.mark_paid(0, "a")
        m.mark_paid(2, "b")
        self.assertEqual(sorted(m.cancel()), [0, 2])


class ViewTests(unittest.TestCase):
    def test_view_never_leaks_opponent_hands(self):
        m = make(3)
        m.begin()
        v = m.view(0)
        self.assertEqual(len(v["hand"]), DU.HAND_SIZE)
        for opp in v["opponents"]:
            self.assertEqual(opp["count"], DU.HAND_SIZE)
            self.assertNotIn("hand", opp)
        flat = repr(v)
        for code in m.hands[1]:
            self.assertNotIn(f"'{code}'", flat)

    def test_result_per_seat_after_game(self):
        m = make(2)
        arrange(m, {0: ["6H"], 1: ["7H", "2C"]}, deck=[])
        m.act(0, {"type": "attack", "card": "6H"})
        m.act(1, {"type": "defend", "card": "7H"})
        self.assertEqual(m.view(0)["result"], "win")
        self.assertEqual(m.view(1)["result"], "lose")


class SimulationTests(unittest.TestCase):
    def drive(self, m, rnd):
        steps = 0
        while m.status == "active" and m.winner is None:
            steps += 1
            if steps > 4000:
                raise AssertionError("партия не закончилась")
            if m.reveal and rnd.random() < 0.5:
                others = [s for s in m.seats if s != m.reveal["cheater"] and m.hands[s]]
                if others:
                    m.act(rnd.choice(others), {"type": "accuse"})
                    continue
            actor = m._actor()
            if actor is None:
                raise AssertionError("нет игрока на ход, но партия идёт")
            m.act(actor, m.bot_choice(actor))
            self.assertEqual(cards_total(m), m.deck_size)

    def test_random_games_for_two_three_four_players(self):
        for n in (2, 3, 4):
            for deck in DU.DECK_SIZES:
                for transfer, cheat in ((False, False), (True, False), (False, True), (True, True)):
                    for seed in range(12):
                        rnd = random.Random(seed * 97 + n * 7 + deck)
                        m = make(n, deck=deck, transfer=transfer, cheat=cheat, seed=seed)
                        m.begin()
                        self.drive(m, rnd)
                        self.assertEqual(m.status, "finished")
                        if m.winner == "draw":
                            self.assertEqual(sum(len(h) for h in m.hands.values()), 0)
                        else:
                            self.assertEqual(len(m.winners), n - 1)
                            self.assertTrue(m.hands[m.durak])
                        self.assertEqual(cards_total(m), deck)


if __name__ == "__main__":
    unittest.main()
