"""KUMAR OS crypto tracker: an in-game market shared by all players.

Prices come from the hour number and the coin id, so every player sees the same curve and
the server keeps no price history. These are game rates, not real market prices.
Each holding keeps units and the napas invested (cost basis), so profit and loss can be shown.
"""
import hashlib, math, time
from kumar_os_plans import PLAN_PRO, plan_rank

COINS = {
 'KUM': {'name': 'Kumarcoin', 'icon': '🟡', 'base': 120.0, 'vol': 0.9},
 'PNT': {'name': 'Panther Token', 'icon': '🐆', 'base': 45.0, 'vol': 1.4},
 'MRK': {'name': 'Mirko Coin', 'icon': '🟣', 'base': 8.0, 'vol': 2.2},
}
FEE = 0.02
POINTS = 24

def price_at(coin, hour):
    meta = COINS[coin]
    seed = int(hashlib.sha256(f"{coin}:{hour}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    wave = math.sin(hour / (5 + len(coin))) * 0.25 + math.sin(hour / 2.7) * 0.12
    noise = (seed - 0.5) * meta['vol'] * 0.5
    return round(meta['base'] * math.exp(wave + noise), 4)

def _hour(now=None):
    return int((time.time() if now is None else float(now)) // 3600)

def _holdings(econ):
    box = econ.get('os_crypto')
    if not isinstance(box, dict):
        box = {}
        econ['os_crypto'] = box
    raw = box.get('holdings')
    if not isinstance(raw, dict):
        raw = {}
        box['holdings'] = raw
    # older saves stored plain unit numbers; they have no cost basis
    for cid, value in list(raw.items()):
        if not isinstance(value, dict):
            raw[cid] = {'units': float(value or 0.0), 'cost': 0.0}
    return raw

def _need_access(econ):
    if 'crypto_tracker' not in econ.get('os_installed_apps', []):
        raise ValueError('Крипто-трекер не установлен.')
    if plan_rank(econ.get('os_plan', 'free')) < plan_rank(PLAN_PRO):
        raise PermissionError('Крипто-трекер доступен на тарифе PRO.')

def snapshot(econ, now=None):
    h = _hour(now)
    holdings = _holdings(econ)
    coins, out, total_value, total_cost = [], {}, 0.0, 0.0
    for cid, meta in COINS.items():
        price = price_at(cid, h)
        before = price_at(cid, h - 24)
        history = [price_at(cid, x) for x in range(h - POINTS + 1, h + 1)]
        pos = holdings.get(cid, {'units': 0.0, 'cost': 0.0})
        units, cost = float(pos['units']), float(pos['cost'])
        value = units * price
        total_value += value
        total_cost += cost
        coins.append({'id': cid, 'name': meta['name'], 'icon': meta['icon'], 'price': price,
                      'change_pct': round((price - before) / before * 100, 2), 'history': history})
        if units > 1e-9:
            out[cid] = {
                'units': round(units, 6), 'cost': round(cost, 2), 'value': round(value, 2),
                'avg_price': round(cost / units, 4) if cost > 0 else None,
                'pnl': round(value - cost, 2),
                'pnl_pct': round((value - cost) / cost * 100, 2) if cost > 0 else None,
            }
    return {
        'coins': coins, 'holdings': out, 'fee_pct': int(FEE * 100),
        'balance': int(econ.get('balance', 0) or 0),
        'total_cost': round(total_cost, 2), 'total_value': round(total_value, 2),
        'total_pnl': round(total_value - total_cost, 2),
        'total_pnl_pct': round((total_value - total_cost) / total_cost * 100, 2) if total_cost > 0 else None,
    }

def buy(econ, coin, amount, now=None):
    from kumar_tx import debit
    _need_access(econ)
    if coin not in COINS:
        raise ValueError('Неизвестная монета.')
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        raise ValueError('Укажи сумму целым числом.')
    if not 1 <= amount <= 1_000_000:
        raise ValueError('Сумма покупки от 1 до 1 000 000 напасов.')
    price = price_at(coin, _hour(now))
    units = round(amount * (1 - FEE) / price, 6)
    debit(econ, amount, reason=f'Крипто: покупка {coin}')
    pos = _holdings(econ).setdefault(coin, {'units': 0.0, 'cost': 0.0})
    pos['units'] = round(pos['units'] + units, 6)
    pos['cost'] = round(pos['cost'] + amount, 2)
    return f'Куплено {units} {coin} по {price} напасов.'

def sell(econ, coin, units, now=None):
    from kumar_tx import credit
    _need_access(econ)
    if coin not in COINS:
        raise ValueError('Неизвестная монета.')
    try:
        units = round(float(units), 6)
    except (TypeError, ValueError):
        raise ValueError('Укажи количество числом.')
    if units <= 0:
        raise ValueError('Количество должно быть больше нуля.')
    pos = _holdings(econ).get(coin, {'units': 0.0, 'cost': 0.0})
    owned = float(pos['units'])
    if units > owned + 1e-9:
        raise ValueError(f'Недостаточно {coin}: есть {owned}.')
    price = price_at(coin, _hour(now))
    proceeds = int(units * price * (1 - FEE))
    share = min(1.0, units / owned) if owned > 0 else 1.0
    left = round(owned - units, 6)
    if left > 1e-6:
        pos['units'] = left
        pos['cost'] = round(float(pos['cost']) * (1 - share), 2)
    else:
        _holdings(econ).pop(coin, None)
    if proceeds > 0:
        credit(econ, proceeds, reason=f'Крипто: продажа {coin}')
    return f'Продано {units} {coin} за {proceeds} напасов.'
