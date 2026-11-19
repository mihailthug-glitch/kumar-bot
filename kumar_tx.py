"""Safe balance operations for Kumar economy.

All money/authority mutations that need integrity should go through here.
Does not await; caller persists via save_memory_to_storage.
"""
from __future__ import annotations

from typing import Any


class TxError(ValueError):
    pass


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
    bal = max(0, _int(econ.get("balance"))) + amount
    # soft cap against overflow abuse
    if bal > 2_000_000_000:
        bal = 2_000_000_000
    econ["balance"] = bal
    if reason and now is not None:
        _ledger(econ, now, reason, amount, 0)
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
    econ["balance"] = bal - amount
    if reason and now is not None and amount:
        _ledger(econ, now, reason, -amount, 0)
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
    total = amount + fee
    debit(from_e, total, reason=reason, now=now)
    credit(to_e, amount, reason=reason, now=now)
    return amount, fee


def _ledger(econ: dict, now: float, reason: str, money: int, authority: int) -> None:
    try:
        from kumar_progression import entry, prepare
        prepare(econ)
        entry(econ, now, reason, money, authority)
    except Exception:
        pass
