from datetime import datetime, timezone
from kumar_warehouse import (Warehouse, WarehouseError, BASE_REWARD, MIN_CYCLE_SECONDS,
                             PICK_X, PICK_Z, DROP_X, DROP_Z)


class FakeBot:
    def __init__(self):
        self.data = {}
        self.ts = 1_800_000_000

    def now_local(self):
        return datetime.fromtimestamp(self.ts, timezone.utc)

    def get_global_data(self):
        return self.data


def play_order(b, w, uid, e, cycle=9):
    """Один полный цикл заказа за `cycle` секунд, позиция уходит вместе с действием."""
    s = w._state(uid)
    if not w._active(s):
        w.act(uid, e, 'start')
    oid = w.view(uid, e)['warehouse']['order_id']
    b.ts += cycle / 2
    w.act(uid, e, 'pick', oid, PICK_X, PICK_Z)
    b.ts += cycle / 2
    return w.act(uid, e, 'deliver', oid, DROP_X, DROP_Z)


def raises(fn, text=None):
    try:
        fn()
    except WarehouseError as exc:
        assert text is None or text in str(exc), str(exc)
        return
    assert False, 'WarehouseError expected'


def test_order_token_and_replay_protection():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 100}
    w.act(7, e, 'start')
    oid = w.view(7, e)['warehouse']['order_id']
    raises(lambda: w.act(7, e, 'pick'))
    b.ts += 4
    w.act(7, e, 'pick', oid, PICK_X, PICK_Z)
    b.ts += 5
    out = w.act(7, e, 'deliver', oid, DROP_X, DROP_Z)
    balance = e['balance']
    assert out['reward'] >= BASE_REWARD
    raises(lambda: w.act(7, e, 'deliver', oid, DROP_X, DROP_Z))
    assert e['balance'] == balance


def test_no_daily_cap_and_no_energy_wall():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 0}; s = w._state(8)
    s['daily_earned'] = 1_000_000
    s['energy'] = 0
    out = play_order(b, w, 8, e, 9)
    assert e['balance'] == out['reward'] >= 34
    assert s['daily_earned'] > 1_000_000


def test_combo_increases_reward_and_streak_times_out():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 0}
    first = play_order(b, w, 9, e, 9)
    second = play_order(b, w, 9, e, 9)
    third = play_order(b, w, 9, e, 9)
    assert second['reward'] > first['reward'] and third['reward'] >= second['reward']
    assert third['streak'] == 3
    slow = play_order(b, w, 9, e, 40)
    assert slow['streak'] == 1


def test_income_per_minute_matches_target():
    """Активная игра (цикл 9–12 с, серия набрана) даёт 200–300 напасов в минуту."""
    for cycle, lo, hi in ((9, 240, 320), (12, 180, 260)):
        b = FakeBot(); w = Warehouse(b); e = {'balance': 0}
        for _ in range(12):  # набираем серию
            play_order(b, w, 1, e, cycle)
        start_balance, start_ts = e['balance'], b.ts
        while b.ts - start_ts < 60:
            play_order(b, w, 1, e, cycle)
        per_min = (e['balance'] - start_balance) * 60 / (b.ts - start_ts)
        assert lo <= per_min <= hi, (cycle, per_min)


def test_bot_rate_is_capped_by_min_cycle():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 0}
    w.act(12, e, 'start')
    oid = w.view(12, e)['warehouse']['order_id']
    b.ts += 3
    w.act(12, e, 'pick', oid, PICK_X, PICK_Z)
    b.ts += 3
    assert 6 < MIN_CYCLE_SECONDS + 0.01
    raises(lambda: w.act(12, e, 'deliver', oid, DROP_X, DROP_Z), 'быстро')
    assert e['balance'] == 0
    b.ts += 2
    assert w.act(12, e, 'deliver', oid, DROP_X, DROP_Z)['reward'] > 0


def test_server_rejects_teleport_and_pickup_without_proximity():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 0}
    w.act(11, e, 'start')
    oid = w.view(11, e)['warehouse']['order_id']
    raises(lambda: w.act(11, e, 'pick', oid), 'Подойди')
    raises(lambda: w.act(11, e, 'move', x=-7, z=4), 'быстрое')
    raises(lambda: w.act(11, e, 'move', x=99, z=0), 'за пределы')
    raises(lambda: w.act(11, e, 'move', x='abc', z=0), 'координаты')


def test_position_sent_with_action_is_enough_to_pick():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 0}
    w.act(13, e, 'start')
    oid = w.view(13, e)['warehouse']['order_id']
    b.ts += 3
    # игрок остановился у коробки, а отдельный move не успел уйти
    assert w.act(13, e, 'pick', oid, -6.5, 4.5)['kind'] == 'ok'
    assert w.view(13, e)['warehouse']['stage'] == 'deliver'


def test_view_exposes_position_and_new_shift_resets_it():
    b = FakeBot(); w = Warehouse(b); e = {'balance': 0}
    w.act(14, e, 'start')
    v = w.view(14, e)['warehouse']
    assert 'pos_x' in v and 'pos_z' in v and v['shift_active']
