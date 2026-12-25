"""Safe balance operations for Kumar economy.

All money/authority mutations that need integrity should go through here.
Does not await; caller persists via save_memory_to_storage.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("kumar.tx")


class TxError(ValueError):
    pass


MAX_BALANCE = 2_000_000_000


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def credit(econ: dict, amount: int, *, reason: str = "", now: float | None = None) -> int:
    """Add napas. Returns new balance. amount must be >= 0."""
    amount = _int(amount)
    if amount < 0:
        raise TxError("credit: отрицательная сумма")
    if amount == 0:
        return _int(econ.get("balance"))
    old_balance = max(0, _int(econ.get("balance")))
    bal = min(MAX_BALANCE, old_balance + amount)
    actual = bal - old_balance
    checkpoint = _checkpoint_before_ledger(econ) if reason and now is not None and actual else None
    econ["balance"] = bal
    if reason and now is not None and actual:
        if _ledger(econ, now, reason, actual, 0):
            _advance_balance_checkpoint(econ, checkpoint, actual)
    return bal


def debit(econ: dict, amount: int, *, reason: str = "", now: float | None = None, allow_partial: bool = False) -> int:
    """Subtract napas. Raises if insufficient unless allow_partial.
    Returns amount actually taken."""
    amount = _int(amount)
    if amount < 0:
        raise TxError("debit: отрицательная сумма")
    if amount == 0:
        return 0
    bal = max(0, _int(econ.get("balance")))
    if bal < amount:
        if not allow_partial:
            raise TxError(f"Не хватает напасов (нужно {amount}, есть {bal}).")
        amount = bal
    checkpoint = _checkpoint_before_ledger(econ) if reason and now is not None and amount else None
    econ["balance"] = bal - amount
    if reason and now is not None and amount:
        if _ledger(econ, now, reason, -amount, 0):
            _advance_balance_checkpoint(econ, checkpoint, -amount)
    return amount


def credit_auth(econ: dict, amount: int) -> int:
    amount = _int(amount)
    if amount == 0:
        return _int(econ.get("authority"))
    auth = max(0, _int(econ.get("authority"))) + amount
    if auth > 2_000_000_000:
        auth = 2_000_000_000
    if auth < 0:
        auth = 0
    econ["authority"] = auth
    return auth


def transfer(from_e: dict, to_e: dict, amount: int, *, fee: int = 0, reason: str = "Перевод", now: float | None = None) -> tuple[int, int]:
    """Move amount from one player to another + optional fee burned from sender.
    Returns (received, fee_paid)."""
    amount = _int(amount)
    fee = max(0, _int(fee))
    if amount <= 0:
        raise TxError("Сумма перевода должна быть > 0")
    if from_e is to_e:
        raise TxError("Нельзя переводить напасы самому себе.")
    recipient_balance = max(0, _int(to_e.get("balance")))
    if recipient_balance + amount > MAX_BALANCE:
        raise TxError("У получателя недостаточно места на балансе для этого перевода.")
    total = amount + fee
    # Все проверки выполняются до первой мутации, чтобы отказ не оставлял частичный перевод.
    sender_balance = max(0, _int(from_e.get("balance")))
    if sender_balance < total:
        raise TxError(f"Не хватает напасов (нужно {total}, есть {sender_balance}).")
    debit(from_e, total, reason=reason, now=now)
    credit(to_e, amount, reason=reason, now=now)
    return amount, fee


def _checkpoint_before_ledger(econ: dict) -> list[int] | None:
    """Prepare and snapshot the balance checkpoint before a ledgered mutation."""
    try:
        from kumar_progression import prepare
        prepare(econ)
        checkpoint = econ.get("ledger_checkpoint")
        if isinstance(checkpoint, (list, tuple)) and len(checkpoint) >= 2:
            return [_int(checkpoint[0]), _int(checkpoint[1])]
    except Exception:
        log.exception("Не удалось подготовить ledger checkpoint")
    return None


def _advance_balance_checkpoint(econ: dict, checkpoint: list[int] | None, delta: int) -> None:
    """Mark an explicitly ledgered balance delta so progression.sync won't log it twice.

    Preserve any earlier, unrecorded balance delta by advancing from the checkpoint
    snapshot rather than overwriting it with the current balance.
    """
    if checkpoint is None:
        return
    checkpoint[0] = max(0, checkpoint[0] + _int(delta))
    econ["ledger_checkpoint"] = checkpoint


def _ledger(econ: dict, now: float, reason: str, money: int, authority: int) -> bool:
    try:
        from kumar_progression import entry, prepare
        econ.setdefault("balance", 0)
        econ.setdefault("authority", 0)
        prepare(econ)
        entry(econ, now, reason, money, authority)
        return True
    except Exception:
        log.exception("Не удалось записать финансовую запись в progression ledger")
        return False
