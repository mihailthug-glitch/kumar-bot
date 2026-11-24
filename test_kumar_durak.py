import random
import unittest
from collections import Counter

import kumar_durak as D
from kumar_durak import DurakError, DurakMatch


class FixedRng(random.Random):
    """Колода без перемешивания: раздача предсказуема, проверяем первый ход."""

    def shuffle(self, x):
        return None


def manual(hands, attacker=0, trump="H", transfer=False, cheat=False, deck=None, deck_size=36):
    """Партия с ручной раздачей. Колода по умолчанию — 4 карты, которые не участвуют в правилах."""
    m = DurakMatch({0: 1, 1: "bot"}, deck_size=deck_size, transfer=transfer, cheat=cheat,
                   rng=random.Random(7))
    m.hands = {0: list(hands[0]), 1: list(hands[1])}
    m.deck = list(deck if deck is not None else ["3C", "4C", "5C", "8C"])
    m.trump = trump
    m.trump_card = m.deck[-1]
    m.attacker = attacker
    m.bout_cap = min(D.MAX_ATTACKS, len(m.hands[1 - attacker]))
    m.phase = "attack"
    m.status = "active"
    return m


def pair(att, att_by, fd=False):
    return {"att": att, "att_by": att_by, "att_fd": fd, "def": None, "def_by": None, "def_fd": False}


def total_cards(m):
    return len(m.deck) + len(m.hands[0]) + len(m.hands[1]) + len(m._table_cards()) + len(m.discard)


class DeckTests(unittest.TestCase):
    def test_deck_sizes_and_ranks(self):
        for size, lowest in ((24, "9"), (36, "6"), (52, "2")):
            deck = D.build_deck(size)
            self.assertEqual(len(deck), size)
            self.assertEqual(len(set(deck)), size)
            self.assertEqual(min(D.value(c) for c in deck), D.RANK_VALUE[lowest])
            self.assertEqual(Counter(D.suit_of(c) for c in deck), Counter({s: size // 4 for s in D.SUITS}))

    def test_wrong_deck_size_rejected(self):
        for bad in (0, 30, "abc", None):
            with self.assertRaises(DurakError):
                D.normalize_deck(bad)

    def test_deal_six_each_and_trump_is_bottom_card(self):
        m = DurakMatch({0: 1, 1: "bot"}, deck_size=52, rng=random.Random(3))
        m.begin()
        self.assertEqual(len(m.hands[0]), 6)
        self.assertEqual(len(m.hands[1]), 6)
        self.assertEqual(len(m.deck), 52 - 12)
        self.assertEqual(m.deck[-1], m.trump_card)
        self.assertEqual(m.trump, D.suit_of(m.trump_card))
        self.assertEqual(total_cards(m), 52)

    def test_first_attacker_holds_lowest_trump(self):
        m = DurakMatch({0: 1, 1: "bot"}, deck_size=36, rng=FixedRng(1))
        m.begin()
        # без перемешивания козырь — C (последняя карта), у игрока 0 есть 6C, самый младший козырь
        self.assertEqual(m.trump, "C")
        self.assertEqual(m.attacker, 0)


class RuleTests(unittest.TestCase):
    def test_same_suit_higher_and_trump_rules(self):
        self.assertTrue(D.beats("9S", "7S", "H"))
        self.assertFalse(D.beats("6S", "7S", "H"))
        self.assertFalse(D.beats("9D", "7S", "H"))
        self.assertTrue(D.beats("6H", "AS", "H"))     # козырь бьёт некозырную
        self.assertFalse(D.beats("AS", "6H", "H"))
        self.assertFalse(D.beats("6H", "7H", "H"))    # козырь на козырь — только старше
        self.assertTrue(D.beats("8H", "7H", "H"))

    def test_wrong_defense_rejected(self):
        m = manual([["7S", "AC"], ["6D", "KD"]])
        m.act(0, {"type": "attack", "card": "7S"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "defend", "card": "6D"})
        self.assertEqual(m.phase, "defend")

    def test_attack_rank_must_match_table(self):
        m = manual([["7S", "7C", "KD"], ["9S", "6D"]])
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        self.assertEqual(m.phase, "attack")           # 7C того же ранга есть — ход не закрыт
        with self.assertRaises(DurakError):
            m.act(0, {"type": "attack", "card": "KD"})
        m.act(0, {"type": "attack", "card": "7C"})
        self.assertEqual(m.phase, "defend")

    def test_bout_ends_automatically_when_nothing_to_add(self):
        m = manual([["7S", "AC"], ["9S", "6D"]])
        before = total_cards(m)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        # AC не подходит по рангу — ход закрыт, защитник становится атакующим
        self.assertEqual(m.attacker, 1)
        self.assertEqual(sorted(m.discard), ["7S", "9S"])
        self.assertEqual(total_cards(m), before)

    def test_take_keeps_attacker_and_puts_table_to_defender(self):
        m = manual([["7S", "AC"], ["6D", "8D"]])
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "take"})
        self.assertIn("7S", m.hands[1])
        self.assertEqual(m.attacker, 0)
        self.assertEqual(m.table, [])
        self.assertEqual(m.phase, "attack")

    def test_attack_limit_is_defender_hand_size(self):
        m = manual([["7S", "7C", "7D"], ["9S"]])
        self.assertEqual(m.bout_cap, 1)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        # лимит — одна карта: подкинуть ещё нельзя, ход закрывается сам
        self.assertEqual(m.attacker, 1)

    def test_pass_only_when_everything_is_beaten(self):
        m = manual([["7S", "AC"], ["6D", "8D"]])
        with self.assertRaises(DurakError):
            m.act(0, {"type": "pass"})                # стола нет
        m.act(0, {"type": "attack", "card": "7S"})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "pass"})                # ход уже у защитника

    def test_turn_order_enforced(self):
        m = manual([["7S", "AC"], ["6D", "8D"]])
        with self.assertRaises(DurakError):
            m.act(1, {"type": "attack", "card": "6D"})
        m.act(0, {"type": "attack", "card": "7S"})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "take"})


class TransferTests(unittest.TestCase):
    def test_transfer_disabled_by_default(self):
        m = manual([["7S", "AC", "QC"], ["7H", "KD"]])
        m.act(0, {"type": "attack", "card": "7S"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "7H"})

    def test_transfer_same_rank_swaps_roles(self):
        m = manual([["7S", "AC", "QC"], ["7H", "KD"]], transfer=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "transfer", "card": "7H"})
        self.assertEqual(m.attacker, 1)               # переводящий теперь атакует
        self.assertEqual(m._actor(), 0)               # прежний атакующий должен побить обе карты
        self.assertEqual(m.phase, "defend")
        self.assertEqual(len(m.table), 2)

    def test_transfer_needs_matching_rank(self):
        m = manual([["7S", "AC", "QC"], ["8H", "KD"]], transfer=True)
        m.act(0, {"type": "attack", "card": "7S"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "8H"})

    def test_transfer_blocked_when_receiver_cannot_cover(self):
        m = manual([["7S", "AC"], ["7H", "KD"]], transfer=True)
        m.act(0, {"type": "attack", "card": "7S"})   # у атакующего останется 1 карта
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "7H"})

    def test_transfer_blocked_after_a_defense(self):
        m = manual([["7S", "7C", "QC"], ["9S", "7H", "KD"]], transfer=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})   # защита уже есть
        m.act(0, {"type": "attack", "card": "7C"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "transfer", "card": "7H"})


class CheatTests(unittest.TestCase):
    def test_cheat_off_rejects_face_down_defense(self):
        m = manual([["7S", "AC"], ["6D", "KD"]], cheat=False)
        m.act(0, {"type": "attack", "card": "7S"})
        with self.assertRaises(DurakError):
            m.act(1, {"type": "defend", "card": "6D", "fd": True})

    def test_face_down_must_be_illegal_and_hidden_from_opponent(self):
        m = manual([["7S", "AC", "QC"], ["9S", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        m.act(0, {"type": "attack", "card": "AC", "fd": True})   # ранга A на столе нет — подлог
        mine, theirs = m.view(0), m.view(1)
        self.assertEqual(mine["table"][1]["att"]["card"], "AC")
        self.assertTrue(theirs["table"][1]["att"]["hidden"])
        self.assertIsNone(theirs["table"][1]["att"]["card"])
        self.assertNotIn("AC", str(theirs))
        self.assertTrue(theirs["can_accuse"])

    def test_legal_card_cannot_be_played_face_down(self):
        m = manual([["7S", "7C", "QC"], ["9S", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "attack", "card": "7C", "fd": True})

    def test_cheat_once_per_game(self):
        m = manual([["7S", "AC", "QC"], ["9S", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        m.act(0, {"type": "attack", "card": "AC", "fd": True})
        m.act(1, {"type": "take"})                    # окно закрыто, стол взят
        self.assertTrue(m.cheat_used[0])
        # новый раунд: на столе 7 — 2 не того ранга, но подлог уже использован
        m.hands[0] = ["2C", "JD"]
        m.table = [{"att": "7S", "att_by": 1, "att_fd": False, "def": "9S", "def_by": 0,
                    "def_fd": False}]
        m.phase, m.attacker, m.bout_cap = "attack", 0, 6
        with self.assertRaises(DurakError):
            m.act(0, {"type": "attack", "card": "2C", "fd": True})

    def test_accuse_takes_table_and_accuser_leads(self):
        m = manual([["7S", "AC", "QC"], ["9S", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        m.act(0, {"type": "attack", "card": "AC", "fd": True})
        m.act(1, {"type": "accuse"})
        for code in ("7S", "9S", "AC"):
            self.assertIn(code, m.hands[0])           # шулер забирает весь стол вместе с подлогом
        self.assertEqual(m.attacker, 1)               # ловивший ходит первым
        self.assertEqual(m.table, [])
        self.assertIsNone(m.reveal)

    def test_window_closes_after_opponent_answers_honestly(self):
        m = manual([["7S", "AC", "QC"], ["9S", "AH", "3D"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        m.act(0, {"type": "attack", "card": "AC", "fd": True})
        m.act(1, {"type": "defend", "card": "AH"})    # AH честно бьёт AC козырем — окно закрыто
        self.assertIsNone(m.reveal)
        with self.assertRaises(DurakError):
            m.act(1, {"type": "accuse"})

    def test_cheater_cannot_accuse_own_card(self):
        m = manual([["7S", "AC", "QC"], ["9S", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        m.act(0, {"type": "attack", "card": "AC", "fd": True})
        with self.assertRaises(DurakError):
            m.act(0, {"type": "accuse"})

    def test_defender_cheat_caught_by_attacker(self):
        m = manual([["7S", "QC", "AC"], ["3D", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "3D", "fd": True})   # 3D не бьёт 7S — подлог
        self.assertEqual(m.phase, "attack")
        self.assertEqual(m.attacker, 0)
        self.assertEqual(m.reveal["by"], 0)
        m.act(0, {"type": "accuse"})                              # атакующий ловит защитника
        self.assertIn("7S", m.hands[1])
        self.assertIn("3D", m.hands[1])
        self.assertEqual(m.attacker, 0)                           # ловивший ходит первым

    def test_attacker_gets_turn_to_cheat_even_without_legal_cards(self):
        m = manual([["7S", "QC"], ["9S", "KD"]], cheat=True)
        m.act(0, {"type": "attack", "card": "7S"})
        m.act(1, {"type": "defend", "card": "9S"})
        # ни QC, ни карт 7/9 нет — но подлог ещё не использован, ход не закрывается сам
        self.assertEqual(m.phase, "attack")
        self.assertEqual(m.attacker, 0)
        m.act(0, {"type": "pass"})
        self.assertEqual(m.attacker, 1)


class EmoteTests(unittest.TestCase):
    def test_emotes_validated_and_rate_limited(self):
        m = manual([["7S"], ["8S"]])
        m.emote(0, "laugh", now=100.0)
        with self.assertRaises(DurakError):
            m.emote(0, "laugh", now=100.5)
        m.emote(0, "laugh", now=103.0)
        with self.assertRaises(DurakError):
            m.emote(1, "not-a-key", now=200.0)
        self.assertEqual(len(m.chat), 2)
        self.assertEqual(m.chat[0]["text"], D.EMOTES["laugh"])

    def test_chat_keeps_last_messages_only(self):
        m = manual([["7S"], ["8S"]])
        for i in range(D.CHAT_KEEP + 10):
            m.emote(0, "heart", now=float(i * 10))
        self.assertEqual(len(m.chat), D.CHAT_KEEP)


class StakeTests(unittest.TestCase):
    def test_stake_limits(self):
        self.assertIsNone(D.normalize_stake(None))
        self.assertEqual(D.normalize_stake({"currency": "napas", "amount": 50}),
                         {"currency": "napas", "amount": 50})
        with self.assertRaises(DurakError):
            D.normalize_stake({"currency": "napas", "amount": 1})
        with self.assertRaises(DurakError):
            D.normalize_stake({"currency": "usd", "amount": 10})
        with self.assertRaises(DurakError):
            D.normalize_stake({"currency": "stars", "amount": 99999})

    def test_payout_takes_fee_from_whole_pot(self):
        self.assertEqual(D.payout(100), 190)          # банк 200 минус 5%
        self.assertEqual(D.payout(1), 1)              # 1.9 → 1

    def test_outcomes(self):
        m = manual([["7S"], ["8S"]])
        m.winner, m.durak = 0, 1
        self.assertEqual(m.outcome(0), "win")
        self.assertEqual(m.outcome(1), "lose")
        m.winner, m.durak = "draw", None
        self.assertEqual(m.outcome(0), "refund")

    def test_stars_wait_for_payment_then_begin(self):
        m = DurakMatch({0: 1, 1: 2}, stake={"currency": "stars", "amount": 25}, rng=random.Random(2))
        self.assertEqual(m.status, "await_pay")
        with self.assertRaises(DurakError):
            m.begin()
        self.assertTrue(m.mark_paid(0, "ch1"))
        self.assertFalse(m.mark_paid(0, "ch2"))       # уже внесено
        self.assertTrue(m.mark_paid(1, "ch3"))
        m.begin()
        self.assertEqual(m.status, "active")

    def test_same_charge_is_counted_once(self):
        m = DurakMatch({0: 1, 1: 2}, stake={"currency": "stars", "amount": 25}, rng=random.Random(2))
        self.assertTrue(m.mark_paid(0, "ch1"))
        self.assertFalse(m.mark_paid(1, "ch1"))       # тот же charge_id второй раз не засчитываем
        self.assertFalse(m.paid[1])

    def test_bot_seat_is_prepaid(self):
        m = DurakMatch({0: 1, 1: "bot"}, stake={"currency": "stars", "amount": 10}, rng=random.Random(2))
        self.assertTrue(m.paid[1])
        m.mark_paid(0, "x")
        m.begin()
        self.assertEqual(m.status, "active")

    def test_precheckout_and_payment_routing(self):
        m = DurakMatch({0: 1, 1: "bot"}, stake={"currency": "stars", "amount": 10}, rng=random.Random(2))
        D.MATCHES.clear()
        D.MATCHES[m.id] = m
        payload = D.stars_payload(m, 1)
        self.assertTrue(D.precheckout_ok(payload, 1, "XTR", 10))
        self.assertFalse(D.precheckout_ok(payload, 1, "XTR", 11))   # сумма не та
        self.assertFalse(D.precheckout_ok(payload, 2, "XTR", 10))   # чужой счёт
        self.assertFalse(D.precheckout_ok(payload, 1, "USD", 10))   # не Stars
        hit = D.on_stars_paid(payload, "charge-1", 10)
        self.assertEqual(hit["result"], "paid")
        self.assertEqual(hit["seat"], 0)
        self.assertEqual(m.status, "active")          # против бота человек один — партия стартует сразу
        self.assertEqual(D.on_stars_paid(payload, "charge-1", 10)["result"], "duplicate")
        D.MATCHES.clear()

    def test_duplicate_and_orphan_payments_never_double_credit(self):
        m = DurakMatch({0: 1, 1: 2}, stake={"currency": "stars", "amount": 10}, rng=random.Random(2))
        D.MATCHES.clear()
        D.MATCHES[m.id] = m
        p1 = D.stars_payload(m, 1)
        self.assertEqual(D.on_stars_paid(p1, "c1", 10)["result"], "paid")
        self.assertEqual(D.on_stars_paid(p1, "c1", 10)["result"], "duplicate")
        self.assertEqual(m.status, "await_pay")       # второй игрок ещё не внёс
        p2 = D.stars_payload(m, 2)
        self.assertEqual(D.on_stars_paid(p2, "c2", 10)["result"], "paid")
        self.assertEqual(m.status, "active")          # оба внесли — партия пошла
        D.MATCHES.clear()
        # партии уже нет (например, отменена): Stars уходят на кредит, не теряются
        self.assertEqual(D.on_stars_paid(p1, "c3", 10)["result"], "orphan")
        self.assertEqual(D.on_stars_paid("hello", "c4", 10)["result"], "invalid")

    def test_cancel_returns_paid_seats(self):
        m = DurakMatch({0: 1, 1: 2}, stake={"currency": "stars", "amount": 10}, rng=random.Random(2))
        m.mark_paid(0, "a")
        self.assertEqual(m.cancel(), [0])
        self.assertEqual(m.status, "cancelled")
        with self.assertRaises(DurakError):
            m.begin()


class ViewTests(unittest.TestCase):
    def test_view_flags_and_trump_visibility(self):
        m = manual([["7S", "AC", "QC"], ["9S", "KD"]])
        v = m.view(0)
        self.assertTrue(v["my_turn"])
        self.assertIn("7S", v["playable"])
        self.assertEqual(v["trump_card"], "8C")
        self.assertEqual(v["opp_count"], 2)
        self.assertEqual(v["hand"].__len__(), 3)
        m.act(0, {"type": "attack", "card": "7S"})
        v1 = m.view(1)
        self.assertTrue(v1["my_turn"])
        self.assertEqual(v1["table"][0]["att"]["card"], "7S")

    def test_view_never_leaks_opponent_hand(self):
        m = manual([["7S", "AC"], ["9S", "KD"]])
        v = m.view(0)
        self.assertEqual(v["opp_count"], 2)
        self.assertNotIn("9S", str(v))
        self.assertNotIn("KD", str(v))


class SimulationTests(unittest.TestCase):
    def play_random_game(self, seed, deck_size, transfer, cheat):
        rng = random.Random(seed)
        m = DurakMatch({0: 1, 1: "bot"}, deck_size=deck_size, transfer=transfer, cheat=cheat,
                       rng=rng, now=lambda: 0.0)
        m.begin()
        steps = 0
        while m.status == "active" and steps < 3000:
            steps += 1
            r = m.reveal
            if r and rng.random() < 0.5:
                m.act(r["by"], {"type": "accuse"})
            else:
                actor = m._actor()
                m.act(actor, m.bot_choice(actor))
            self.assertEqual(total_cards(m), deck_size, f"карты потерялись: seed={seed}")
        return m, steps

    def test_random_games_always_finish_and_keep_cards(self):
        for seed in range(40):
            for deck_size in D.DECK_SIZES:
                for transfer, cheat in ((False, False), (True, False), (False, True), (True, True)):
                    m, steps = self.play_random_game(seed, deck_size, transfer, cheat)
                    where = f"seed={seed} deck={deck_size} transfer={transfer} cheat={cheat}"
                    self.assertEqual(m.status, "finished", where)
                    self.assertIn(m.winner, (0, 1, "draw"), where)
                    if m.winner == "draw":
                        self.assertIsNone(m.durak, where)
                    else:
                        self.assertEqual(m.durak, 1 - m.winner, where)

    def test_run_bots_stops_when_human_must_move(self):
        m = DurakMatch({0: 1, 1: "bot"}, deck_size=36, transfer=True, cheat=True, rng=random.Random(11))
        m.begin()
        m.run_bots()
        if m.status == "active":
            self.assertEqual(m._actor(), 0)
            self.assertEqual(total_cards(m), 36)


if __name__ == "__main__":
    unittest.main()
