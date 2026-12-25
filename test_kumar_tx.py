"""Tests for kumar_tx safe balance helpers."""
from kumar_tx import credit, debit, transfer, TxError


def test_credit_debit():
    e = {"balance": 1000}
    credit(e, 500)
    assert e["balance"] == 1500
    taken = debit(e, 200)
    assert taken == 200 and e["balance"] == 1300


def test_debit_insufficient():
    e = {"balance": 50}
    try:
        debit(e, 100)
        assert False, "should raise"
    except TxError:
        pass
    assert e["balance"] == 50


def test_transfer_with_fee():
    a, b = {"balance": 1000}, {"balance": 0}
    got, fee = transfer(a, b, 100, fee=10)
    assert got == 100 and fee == 10
    assert a["balance"] == 890 and b["balance"] == 100


def test_no_negative_credit():
    e = {"balance": 10}
    try:
        credit(e, -5)
        assert False
    except TxError:
        pass


def test_credit_ledger_records_actual_capped_amount():
    from kumar_tx import MAX_BALANCE
    e = {"balance": MAX_BALANCE - 5, "authority": 0}
    credit(e, 10, reason="cap test", now=123.0)
    assert e["balance"] == MAX_BALANCE
    assert e["ledger"][-1]["money"] == 5


def test_credit_ledger_updates_checkpoint_and_sync_does_not_duplicate():
    from kumar_progression import sync
    e = {"balance": 1000, "authority": 0}
    credit(e, 8232, reason="test reward", now=123.0)
    assert e["balance"] == 9232
    assert e["ledger"][-1]["money"] == 8232
    assert e["ledger_checkpoint"] == [9232, 0]
    before = len(e["ledger"])
    sync(e, [], 123.0)
    assert len(e["ledger"]) == before


def test_debit_ledger_updates_checkpoint_and_sync_does_not_duplicate():
    from kumar_progression import sync
    e = {"balance": 1000, "authority": 0}
    debit(e, 250, reason="test purchase", now=123.0)
    assert e["balance"] == 750
    assert e["ledger"][-1]["money"] == -250
    assert e["ledger_checkpoint"] == [750, 0]
    before = len(e["ledger"])
    sync(e, [], 123.0)
    assert len(e["ledger"]) == before


def test_ledger_checkpoint_preserves_prior_untracked_balance_delta():
    from kumar_progression import sync
    e = {"balance": 1000, "authority": 0, "ledger_checkpoint": [900, 0]}
    credit(e, 100, reason="explicit reward", now=123.0)
    assert e["ledger_checkpoint"] == [1000, 0]
    sync(e, [], 124.0)
    assert e["ledger"][-1]["money"] == 100
    assert len(e["ledger"]) == 2


def test_transfer_rejects_recipient_overflow_without_mutation():
    from kumar_tx import MAX_BALANCE
    a, b = {"balance": 100}, {"balance": MAX_BALANCE - 5}
    try:
        transfer(a, b, 10)
        assert False, "must reject transfer that would overflow recipient balance"
    except TxError:
        pass
    assert a["balance"] == 100
    assert b["balance"] == MAX_BALANCE - 5


def test_transfer_rejects_same_account_without_mutation():
    a = {"balance": 100}
    try:
        transfer(a, a, 10)
        assert False, "must reject self-transfer"
    except TxError:
        pass
    assert a["balance"] == 100


if __name__ == "__main__":
    test_credit_debit()
    test_debit_insufficient()
    test_transfer_with_fee()
    test_no_negative_credit()
    test_credit_ledger_records_actual_capped_amount()
    test_transfer_rejects_recipient_overflow_without_mutation()
    test_transfer_rejects_same_account_without_mutation()
    test_credit_ledger_updates_checkpoint_and_sync_does_not_duplicate()
    test_debit_ledger_updates_checkpoint_and_sync_does_not_duplicate()
    test_ledger_checkpoint_preserves_prior_untracked_balance_delta()
    print("tx tests ok")
