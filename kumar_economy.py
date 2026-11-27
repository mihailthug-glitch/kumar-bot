"""Economy rules shared by chat and WebApp (amounts are integer napas)."""
from kumar_contacts import vehicle

KEBAB_SHOP_PRICE = 20000
REPAIR_PRICE = 5000
ADS_PRICE = 15000
ZAMUT_COOLDOWN = 3
ZAMUT_REWARD = (180, 260)
GREEN_MULTIPLIER = 36  # total return including stake; 2.7% * 36 = 97.2%


DAILY_REWARD_MIN = 2000
DAILY_REWARD_CAP = 10000   # потолок ежедневной награды: без него рост баланса экспоненциальный


def daily_reward(balance, fraction):
    return min(DAILY_REWARD_CAP, max(DAILY_REWARD_MIN, round(max(0, balance) * fraction)))


def daily_reward_final(balance, fraction, multiplier=1.0):
    """Итоговая награда с множителем привилегий. Потолок действует и после множителя."""
    return min(DAILY_REWARD_CAP, int(daily_reward(balance, fraction) * multiplier))


def capped_percent(value, share, cap):
    return min(cap * 100, max(1, round(value * share))) if value > 0 else 0


def reserve_zamut(econ, now):
    """Reserve before any await; shared persisted cooldown across both clients."""
    remaining = max(0, int(econ.get('zamut_ready_ts', 0) - now + .999))
    if remaining:
        return f'Следующий замут через {remaining} сек.'
    # Travel supplies the delay: 3s on foot, 2s BMW, 1s Boomer.
    duration = (vehicle(econ) or {}).get('wait', 3)
    econ['zamut_ready_ts'] = now + duration
    return ''


def net_shop_yield(biz, economy, gross):
    worker = economy.get(str(biz.get('worker_id')))
    if biz.get('worker_id') is None or not isinstance(worker, dict):
        return gross
    return (gross[0] - max(0, min(500, int(biz.get('wage_napas', 0)))),
            gross[1] - max(0, min(30, int(biz.get('wage_auth', 0)))))


def zamut_authority(items, econ=None):
    base = (vehicle(econ) or {}).get('auth', 25) if econ is not None else (60 if 'boomer' in items else 40 if 'bmw_e39' in items else 25)
    return base + (5 if 'lucky_chain' in items else 0)


def zamut_profit(profit, econ):
    return profit * (100 + (vehicle(econ) or {}).get('profit', 0)) // 100


EXTRA_ITEMS = {
    'sneakers': (2500, '👟', 'Тихие кроссовки', '+2% к шансу находа'),
    'lucky_chain': (12000, '📿', 'Цепь удачи', '+5 авторитета за успешный замут'),
}
