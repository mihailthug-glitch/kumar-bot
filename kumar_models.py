"""Typed persistent records for Kumar bot.

All records intentionally use JSON-compatible primitive values so existing
LONG_TERM_MEMORY snapshots remain backwards compatible.
"""
from typing import TypedDict


class EconomyRecord(TypedDict, total=False):
    name: str
    nickname: str
    balance: int
    authority: int
    kebabs: int
    reputation: int
    last_free_ts: float
    items: list[str]
    clan_id: str | None
    pet: dict | None
    # Privilege system (defaults applied in get_user_economy for migration)
    status: str          # 'none' | 'vip' | 'premium'
    role: str            # 'user' | 'admin' | 'owner'
    custom_title: str    # up to 20 chars, available for premium+
    temp_debuff: str     # temporary fun title set by admins/owner
    god_mode: bool       # admin/owner x10 farm toggle
    # KUMAR OS (independent of status/role)
    os_plan: str         # 'free' | 'pro' | 'ultra'
    os_plan_ts: float    # when current plan was set
    os_modules: dict     # module_id -> bool
    os_settings: dict    # notify_os, compact_mode, ai_style, ...
    os_history: list     # recent OS actions
    os_automations: list # user-defined rules
    os_stats: dict       # opens, toggles, ...


class MissionRecord(TypedDict, total=False):
    id: str
    user_id: int
    target_id: int
    started_ts: float
    ends_ts: float
    status: str
    result: str


class EventRecord(TypedDict, total=False):
    id: str
    type: str
    title: str
    desc: str
    options: list[dict]
    started_ts: float
    ends_ts: float
    participants: dict


class ClanRecord(TypedDict, total=False):
    id: str
    name: str
    emoji: str
    owner_id: int
    members: list[int]
    balance: int
    authority: int
    created_ts: float
    description: str
    level: int
    roles: dict[str, str]
    contributions: dict[str, int]
    history: list[dict]
    war_ready_ts: float


class TerritoryRecord(TypedDict, total=False):
    id: str
    name: str
    clan_id: str | None
    captured_ts: float
    last_tick_ts: float


class MarketOffer(TypedDict):
    id: str
    item: str
    title: str
    price: int
    expires_ts: float
    scam_chance: float
