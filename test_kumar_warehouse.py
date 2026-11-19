from datetime import datetime, timezone
from kumar_warehouse import Warehouse, WarehouseError, BASE_REWARD

class FakeBot:
    def __init__(self):
        self.data = {}
        self.ts = 1_800_000_000
    def now_local(self):
        return datetime.fromtimestamp(self.ts, timezone.utc)
    def get_global_data(self):
        return self.data

def complete_order(b, w, uid, economy, delivery_seconds=5):
    state = w._state(uid)
    if not w._active(state):
        w.act(uid, economy, 'start')
    order_id = w.view(uid, economy)['warehouse']['order_id']
    b.ts += 1
    w.act(uid, economy, 'move', x=-7, z=4)
    w.act(uid, economy, 'pick', order_id)
    b.ts += 2
    w.act(uid, economy, 'move', x=8, z=5)
    b.ts += delivery_seconds
    return w.act(uid, economy, 'deliver', order_id)

def test_order_token_and_replay_protection():
    b=FakeBot();w=Warehouse(b);e={'balance':100};w.act(7,e,'start')
    oid=w.view(7,e)['warehouse']['order_id']
    try:w.act(7,e,'pick')
    except WarehouseError:pass
    else:assert False
    b.ts+=1;w.act(7,e,'move',x=-7,z=4);w.act(7,e,'pick',oid)
    b.ts+=2;w.act(7,e,'move',x=8,z=5);b.ts+=5
    out=w.act(7,e,'deliver',oid);balance=e['balance']
    assert out['reward'] >= BASE_REWARD
    try:w.act(7,e,'deliver',oid)
    except WarehouseError:pass
    else:assert False
    assert e['balance']==balance

def test_no_daily_cap_and_rewards_support_target_rate():
    b=FakeBot();w=Warehouse(b);e={'balance':0};s=w._state(8)
    s['daily_earned']=1_000_000
    out=complete_order(b,w,8,e,5)
    assert out['reward'] >= 30
    assert e['balance']==out['reward']
    assert s['daily_earned'] > 1_000_000

def test_combo_increases_reward():
    b=FakeBot();w=Warehouse(b);e={'balance':0}
    first=complete_order(b,w,9,e,5)
    second=complete_order(b,w,9,e,5)
    assert second['reward'] > first['reward']
    assert second['streak']==2

def test_no_energy_wall():
    b=FakeBot();w=Warehouse(b);e={'balance':0};s=w._state(10)
    s['energy']=0
    w.act(10,e,'start')
    assert w._active(s)

def test_server_rejects_teleport_and_pickup_without_proximity():
    b=FakeBot();w=Warehouse(b);e={'balance':0};w.act(11,e,'start')
    try:w.act(11,e,'move',x=8,z=5)
    except WarehouseError:pass
    else:assert False
    oid=w.view(11,e)['warehouse']['order_id']
    try:w.act(11,e,'pick',oid)
    except WarehouseError as exc:assert 'Подойди' in str(exc)
    else:assert False
