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
    print("tx tests ok")


def test_direct_credits_are_not_repeated_by_progression_sync():
    from kumar_progression import prepare, sync
    e = {"balance": 100, "authority": 0}
    prepare(e)
    credit(e, 8232, reason="Kebab income", now=123.0)
    sync(e, [], now=123.0, reason="Игровое действие")
    rows = [row for row in e["ledger"] if row.get("money") == 8232]
    assert len(rows) == 1
    assert e["balance"] == 8332
