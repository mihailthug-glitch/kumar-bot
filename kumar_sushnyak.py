"""Правила механики сушняка Кумара (без зависимостей от Telegram/хранилища)."""
from __future__ import annotations

SUSHNYAK_WALK_SECONDS = 20 * 60
SUSHNYAK_ATTACK_SECONDS = 5 * 60
SUSHNYAK_DEFEND_CHANCE = 0.51
SUSHNYAK_HIRE_BALANCE_SHARE = 0.20
SUSHNYAK_ATTACK_LOOT_SHARE = 0.25
SUSHNYAK_WALK_REWARD_SHARE = 0.04
SUSHNYAK_WALK_AUTHORITY_LOSS_SHARE = 0.03


def percent_amount(balance: int, share: float, *, minimum: int = 1) -> int:
    """Округлённая доля баланса; при нулевом балансе возвращает 0."""
    balance = max(0, int(balance))
    if balance == 0:
        return 0
    return max(minimum, int(round(balance * share)))


def mission_is_active(mission: object) -> bool:
    return isinstance(mission, dict) and mission.get("status") in {
        "walking", "athletes_attack"
    }
