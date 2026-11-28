"""Server-side services for public Kumar World buildings."""
from __future__ import annotations

import kumar_world as KW
from kumar_tx import debit, credit, TxError

MAX_HEALTH = 100
HEAL_AMOUNT = 25
HEAL_PRICE = 150
BANK_TX_KEEP = 20000

class ServiceError(ValueError):
    pass

def _world(root):
    w = KW._root(root)
    w.setdefault('bank_accounts', {})
    w.setdefault('service_txs', [])
    w.setdefault('police_reports', [])
    return w

def _tx(root, uid, tx_id, action):
    tx_id = str(tx_id or '').strip()
    if not tx_id or len(tx_id) > 64:
        raise ServiceError('Не указан корректный ID операции.')
    key = f'{KW._key(uid)}:{action}:{tx_id}'
    return key, key in _world(root)['service_txs']

def bank(root, econ, uid, action, amount, tx_id, now):
    if action not in ('deposit', 'withdraw'):
        raise ServiceError('Неизвестная банковская операция.')
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1 or amount > 1_000_000:
        raise ServiceError('Сумма должна быть от 1 до 1 000 000 напасов.')
    key, duplicate = _tx(root, uid, tx_id, 'bank_' + action)
    if duplicate:
        return {'duplicate': True}
    w = _world(root)
    account = w['bank_accounts'].setdefault(KW._key(uid), 0)
    try:
        if action == 'deposit':
            if account + amount > 2_000_000_000:
                raise ServiceError('На банковском счёте недостаточно места.')
            debit(econ, amount, reason='Kumar World: пополнение банковского счёта', now=now)
            w['bank_accounts'][KW._key(uid)] = account + amount
        else:
            if account < amount:
                raise ServiceError('На банковском счёте недостаточно средств.')
            credit(econ, amount, reason='Kumar World: снятие с банковского счёта', now=now)
            w['bank_accounts'][KW._key(uid)] = account - amount
    except TxError as exc:
        raise ServiceError(str(exc)) from exc
    w['service_txs'].append(key)
    del w['service_txs'][:-BANK_TX_KEEP]
    return {'duplicate': False, 'balance': w['bank_accounts'][KW._key(uid)], 'amount': amount}

def heal(root, econ, uid, tx_id, now):
    key, duplicate = _tx(root, uid, tx_id, 'hospital_heal')
    if duplicate:
        return {'duplicate': True}
    ch = KW._char(root, uid)
    health = max(0, min(MAX_HEALTH, int(ch.get('health', MAX_HEALTH))))
    if health >= MAX_HEALTH:
        raise ServiceError('Здоровье уже полностью восстановлено.')
    restored = min(HEAL_AMOUNT, MAX_HEALTH - health)
    try:
        debit(econ, HEAL_PRICE, reason='Kumar World: лечение в больнице', now=now)
    except TxError as exc:
        raise ServiceError(str(exc)) from exc
    ch['health'] = health + restored
    w = _world(root)
    w['service_txs'].append(key)
    del w['service_txs'][:-BANK_TX_KEEP]
    return {'duplicate': False, 'health': ch['health'], 'restored': restored, 'price': HEAL_PRICE}

def police_report(root, uid, text, now):
    text = ' '.join(str(text or '').split())
    if len(text) < 8 or len(text) > 300:
        raise ServiceError('Обращение должно содержать от 8 до 300 символов.')
    w = _world(root)
    reports = w['police_reports']
    # Anti-spam: at most one report per player per 60 seconds.
    last_own = next((r for r in reversed(reports) if r.get('uid') == KW._key(uid)), None)
    if last_own and now - float(last_own.get('ts', 0)) < 60:
        raise ServiceError('Подожди минуту перед следующим обращением.')
    report_id = f"P{int(now)}-{KW._key(uid)}"
    reports.append({'id': report_id, 'uid': KW._key(uid), 'text': text, 'ts': int(now), 'status': 'new'})
    del reports[:-200]
    return {'report_id': report_id, 'status': 'new'}
