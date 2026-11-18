"""Economy rules shared by chat and WebApp (amounts are integer napas)."""
KEBAB_SHOP_PRICE = 20000
REPAIR_PRICE = 5000
ADS_PRICE = 15000
ZAMUT_COOLDOWN = 3
ZAMUT_REWARD = (180, 260)
GREEN_MULTIPLIER = 36  # total return including stake; 2.7% * 36 = 97.2%


def daily_reward(balance, fraction):
    return max(2000, round(max(0, balance) * fraction))


def capped_percent(value, share, cap):
    return min(cap * 100, max(1, round(value * share))) if value > 0 else 0


def reserve_zamut(econ, now):
    """Reserve before any await; shared persisted cooldown across both clients."""
    remaining = max(0, int(econ.get('zamut_ready_ts', 0) - now + .999))
    if remaining:
        return f'Следующий замут через {remaining} сек.'
    # Travel supplies the delay: 3s on foot, 2s BMW, 1s Boomer.
    duration = 1 if 'boomer' in econ.get('items', []) else 2 if 'bmw_e39' in econ.get('items', []) else 3
    econ['zamut_ready_ts'] = now + duration
    return ''


def net_shop_yield(biz, economy, gross):
    worker = economy.get(str(biz.get('worker_id')))
    if biz.get('worker_id') is None or not isinstance(worker, dict):
        return gross
    return (gross[0] - max(0, min(500, int(biz.get('wage_napas', 0)))),
            gross[1] - max(0, min(30, int(biz.get('wage_auth', 0)))))


def zamut_authority(items):
    return (60 if 'boomer' in items else 40 if 'bmw_e39' in items else 25) + (5 if 'lucky_chain' in items else 0)


EXTRA_ITEMS = {
    'sneakers': (2500, '👟', 'Тихие кроссовки', '+2% к шансу находа'),
    'lucky_chain': (12000, '📿', 'Цепь удачи', '+5 авторитета за успешный замут'),
}
