"""Unit tests for VIP / PREMIUM / ADMIN / OWNER privilege system."""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import bot as B


def setup_module():
    B.LONG_TERM_MEMORY.clear()
    B._GLOBAL_DATA_CACHE = None
    B._GLOBAL_DATA_ROOT_ID = None
    B._ECONOMY_READY.clear()
    B._ECONOMY_READY_ROOT_ID = None


def test_owner_forced():
    e = B.get_user_economy(B.OWNER_TELEGRAM_ID, "Owner")
    assert e["role"] == "owner"
    assert B.is_owner(B.OWNER_TELEGRAM_ID)
    assert B.is_admin(B.OWNER_TELEGRAM_ID)


def test_default_user():
    e = B.get_user_economy(111, "Test")
    assert e.get("status") == "none"
    assert e.get("role") == "user"
    assert not B.is_admin(111)
    assert not B.is_owner(111)


def test_privilege_multipliers_vip():
    e = B.get_user_economy(222, "Vip")
    e["status"] = "vip"
    m = B.privilege_multipliers(e)
    assert m["farm"] == 1.5
    assert m["cooldown"] == 0.75
    assert abs(m["warehouse_cap"] - 1.4) < 0.01


def test_privilege_multipliers_premium():
    e = B.get_user_economy(333, "Prem")
    e["status"] = "premium"
    m = B.privilege_multipliers(e)
    assert m["farm"] == 2.5
    assert m["cooldown"] == 0.5
    assert m["mega_chance"] == 0.20
    assert m["transfer_fee"] == 0.0


def test_admin_equals_premium():
    e = B.get_user_economy(444, "Adm")
    e["role"] = "admin"
    e["status"] = "none"
    m = B.privilege_multipliers(e)
    assert m["farm"] == 2.5
    assert B.get_effective_status(e) == "premium"


def test_god_mode():
    e = B.get_user_economy(B.OWNER_TELEGRAM_ID)
    e["god_mode"] = True
    m = B.privilege_multipliers(e)
    assert m["farm"] == 10.0
    assert m["cooldown"] == 0.0


def test_cannot_demote_true_owner_logic():
    # Pure logic: is_owner always true for OWNER_TELEGRAM_ID
    assert B.is_owner(B.OWNER_TELEGRAM_ID)
    e = B.get_user_economy(B.OWNER_TELEGRAM_ID)
    e["role"] = "user"  # attempt demote in memory
    # get_user_economy re-forces it
    e2 = B.get_user_economy(B.OWNER_TELEGRAM_ID)
    assert e2["role"] == "owner"


def test_format_prefix():
    e = B.get_user_economy(555, "Nick")
    e["nickname"] = "Cool"
    e["status"] = "vip"
    assert "[VIP]" in B.format_player_prefix(e)
    e["status"] = "premium"
    e["custom_title"] = "King"
    assert "[PREMIUM]" in B.format_player_prefix(e)
    e["role"] = "admin"
    assert "[ADMIN]" in B.format_player_prefix(e)


def test_zamut_wait_reduction():
    e = B.get_user_economy(666, "Z")
    e["status"] = "vip"
    # vehicle default wait 3
    w = B.get_zamut_wait_seconds([], e)
    assert w <= 3
    e["status"] = "premium"
    w2 = B.get_zamut_wait_seconds([], e)
    assert w2 <= 2
    e["role"] = "owner"
    e["god_mode"] = True
    assert B.get_zamut_wait_seconds([], e) == 0


def test_transfer_fee_mult():
    e = B.get_user_economy(777, "Fee")
    e["status"] = "none"
    assert B.privilege_multipliers(e)["transfer_fee"] == 1.0
    e["status"] = "vip"
    assert B.privilege_multipliers(e)["transfer_fee"] == 0.5
    e["status"] = "premium"
    assert B.privilege_multipliers(e)["transfer_fee"] == 0.0


def test_racketeer_flag():
    e = B.get_user_economy(888, "Rack")
    e["status"] = "vip"
    assert not B.privilege_multipliers(e)["racketeer"]
    e["status"] = "premium"
    assert B.privilege_multipliers(e)["racketeer"]


if __name__ == "__main__":
    setup_module()
    test_owner_forced()
    test_default_user()
    test_privilege_multipliers_vip()
    test_privilege_multipliers_premium()
    test_admin_equals_premium()
    test_god_mode()
    test_cannot_demote_true_owner_logic()
    test_format_prefix()
    test_zamut_wait_reduction()
    test_transfer_fee_mult()
    test_racketeer_flag()
    print("All privilege tests passed.")