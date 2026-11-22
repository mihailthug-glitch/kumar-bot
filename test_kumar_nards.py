import random

import kumar_nards as N
from kumar_nards import WHITE, BLACK, NardsError, NardsMatch


def empty():
    st = N.new_game()
    for p in range(25):
        st["pts"][WHITE][p] = 0
        st["pts"][BLACK][p] = 0
    st.update(phase="play", turn=WHITE, rolled=True, dice=[])
    return st


def test_start_position_has_15_each_and_mirrors():
    st = N.new_game()
    assert N.total_checkers(st, WHITE) == 15 and N.total_checkers(st, BLACK) == 15
    # белые: 2 на абс.1, 5 на абс.12, 3 на абс.17, 5 на абс.19
    assert st["pts"][WHITE][1] == 2 and st["pts"][WHITE][19] == 5
    # чёрные начинают с абс.13
    assert N._abs(BLACK, 1) == 13 and N._rel(BLACK, 13) == 1
    for a in range(1, 25):
        assert N._rel(BLACK, N._abs(BLACK, a)) == a


def test_opening_higher_die_starts_with_both_dice():
    st = N.new_game()

    class Dice:
        def __init__(self, vals):
            self.vals = list(vals)

        def randint(self, a, b):
            return self.vals.pop(0)
    assert N.roll_opening(st, WHITE, Dice([2])) == "wait"
    assert N.roll_opening(st, BLACK, Dice([5])) == "start"
    assert st["turn"] == BLACK and sorted(st["dice"]) == [2, 5]


def test_tie_resets_opening():
    st = N.new_game()
    st["opening"] = {WHITE: 4, BLACK: None}

    class R:
        def randint(self, a, b):
            return 4
    assert N.roll_opening(st, BLACK, R()) == "tie"
    assert st["opening"] == {WHITE: None, BLACK: None}


def test_blocked_point_cannot_be_entered():
    st = empty()
    st["pts"][WHITE][1] = 1
    st["pts"][BLACK][N._rel(BLACK, 3)] = 2     # два чёрных блокируют абс.3
    st["dice"] = [2]
    steps = N.legal_steps(st)
    assert all(N.describe(WHITE, s)[1] != 3 for s in steps)


def test_single_enemy_is_hit_and_goes_to_bar():
    st = empty()
    st["pts"][WHITE][1] = 1
    st["pts"][BLACK][N._rel(BLACK, 3)] = 1    # одиночка чёрных на абс.3
    st["dice"] = [2]
    N.move(st, WHITE, 1, 3)
    assert st["bar"][BLACK] == 1
    assert st["pts"][WHITE][3] == 1


def test_bar_entry_uses_die_value():
    st = empty()
    st["bar"][WHITE] = 1
    st["dice"] = [5]
    N.move(st, WHITE, "bar", 5)
    assert st["bar"][WHITE] == 0 and st["pts"][WHITE][5] == 1


def test_must_use_max_dice_when_possible():
    st = empty()
    st["pts"][WHITE][1] = 1
    st["pts"][WHITE][20] = 1
    st["dice"] = [3, 2]
    # ход 1+3 затем 2 возможен, и 1+2 затем 3 тоже; ход 20+3 затем 2 тоже.
    # Нельзя сделать только один ход, если можно сделать два.
    steps = N.legal_steps(st)
    assert steps and all(s["die"] in (2, 3) for s in steps)
    st2 = empty()
    st2["pts"][WHITE][23] = 1          # один ход влезает, второй нет
    st2["dice"] = [6, 1]
    steps2 = N.legal_steps(st2)
    # 23+1=24 (можно), 23+6 — нет. Значит единственный возможный путь: сначала 1
    assert [s["die"] for s in steps2] == [1]


def test_bear_off_exact_and_higher_only_when_no_checkers_behind():
    st = empty()
    for p in range(19, 25):
        st["pts"][WHITE][p] = 0
    st["pts"][WHITE][24] = 1      # на 24: выход кубиком 1
    st["pts"][WHITE][22] = 13    # 13 шашек в доме, плюс 1 = 14, пусть 15
    st["pts"][WHITE][19] = 1
    st["dice"] = [1]
    assert any(s["from"] == 24 for s in N.legal_steps(st))
    # если шашка на 19 позади, кубик 6 с 22 не даёт выхода (сзади есть шашка на 19)
    st2 = empty()
    st2["pts"][WHITE][19] = 1
    st2["pts"][WHITE][22] = 14
    st2["dice"] = [4]
    assert not any(s["from"] == 22 for s in N.legal_steps(st2))


def test_winner_and_mars_multiplier():
    st = empty()
    st["off"][WHITE] = 14
    st["pts"][WHITE][24] = 1
    st["dice"] = [1]
    N.move(st, WHITE, 24, "off")
    assert st["winner"] == WHITE and st["phase"] == "over"
    assert st["mult"] == 2     # чёрные не вывели ни одной


def test_total_checkers_conserved_random_games():
    rng = random.Random(42)
    for _ in range(40):
        st = N.new_game()
        N.roll_opening(st, WHITE, rng)
        N.roll_opening(st, BLACK, rng)
        steps = 0
        while st["winner"] is None and steps < 3000:
            steps += 1
            if st["phase"] == "opening":
                break
            if not st["rolled"]:
                N.roll_dice(st, st["turn"], rng)
                continue
            options = N.legal_steps(st)
            if not options:
                N.end_turn(st)
                continue
            s = rng.choice(options)
            frm, to = N.describe(st["turn"], s)
            N.move(st, st["turn"], frm, to)
            for p in (WHITE, BLACK):
                assert N.total_checkers(st, p) == 15
        assert steps < 3000


def test_bot_plays_full_game_against_human_seat():
    rng = random.Random(7)
    m = NardsMatch({WHITE: 111, BLACK: "bot"}, rng=rng)
    for _ in range(5000):
        if m.st["winner"]:
            break
        v = m.view(111)
        if v["can_roll"]:
            m.roll(111)
        elif v["legal"]:
            pick = v["legal"][0]
            m.move(111, pick["from"], pick["to"])
        else:
            # ход бота уже сделан внутри roll/move; человек без ходов — передача хода
            assert v["my_turn"] is False or m.st["rolled"] is False
            if m.st["turn"] == WHITE and not m.st["rolled"]:
                m.roll(111)
    assert m.st["winner"] in (WHITE, BLACK)


def test_non_participant_and_wrong_turn_rejected():
    m = NardsMatch({WHITE: 1, BLACK: 2}, rng=random.Random(3))
    try:
        m.roll(99)
        raise AssertionError("expected error")
    except NardsError:
        pass
    m.st["phase"] = "play"
    m.st["turn"] = WHITE
    m.st["rolled"] = False
    try:
        m.roll(2)
        raise AssertionError("expected error")
    except NardsError:
        pass
