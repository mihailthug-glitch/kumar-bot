"""KUMAR OS crypto tracker: an in-game market shared by all players.

Prices are generated from the hour number and the coin id, so every player sees the
same curve and the server never stores a price history. These are game rates, not real
market prices. Buying and selling use the same balance as everything else in the bot.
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

def _ensure(econ):
    box = econ.get('os_crypto')
    if not isinstance(box, dict):
        box = {}
        econ['os_crypto'] = box
    holdings = box.get('holdings')
    if not isinstance(holdings, dict):
        box['holdings'] = {}
    return box['holdings']

def _need_access(econ):
    if 'crypto_tracker' not in econ.get('os_installed_apps', []):
        raise ValueError('Крипто-трекер не установлен.')
    if plan_rank(econ.get('os_plan', 'free')) < plan_rank(PLAN_PRO):
        raise PermissionError('Крипто-трекер доступен на тарифе PRO.')

def snapshot(econ, now=None):
    h = _hour(now)
    holdings = _ensure(econ)
    coins, out_holdings, total = [], {}, 0.0
    for cid, meta in COINS.items():
        now_price = price_at(cid, h)
        before = price_at(cid, h - 24)
        history = [price_at(cid, x) for x in range(h - POINTS + 1, h + 1)]
        units = float(holdings.get(cid, 0.0))
        value = units * now_price
        total += value
        coins.append({'id': cid, 'name': meta['name'], 'icon': meta['icon'], 'price': now_price,
                      'change_pct': round((now_price - before) / before * 100, 2), 'history': history})
        out_holdings[cid] = {'units': round(units, 6), 'value': round(value, 2)}
    return {'coins': coins, 'holdings': out_holdings, 'total_value': round(total, 2), 'fee_pct': int(FEE * 100)}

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
    holdings = _ensure(econ)
    holdings[coin] = round(float(holdings.get(coin, 0.0)) + units, 6)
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
    holdings = _ensure(econ)
    owned = float(holdings.get(coin, 0.0))
    if units <= 0:
        raise ValueError('Количество должно быть больше нуля.')
    if units > owned + 1e-9:
        raise ValueError(f'Недостаточно {coin}: есть {owned}.')
    price = price_at(coin, _hour(now))
    proceeds = int(units * price * (1 - FEE))
    left = round(owned - units, 6)
    holdings[coin] = left if left > 1e-6 else 0.0
    if proceeds > 0:
        credit(econ, proceeds, reason=f'Крипто: продажа {coin}')
    return f'Продано {units} {coin} за {proceeds} напасов.'
