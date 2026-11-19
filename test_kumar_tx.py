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


if __name__ == "__main__":
    test_credit_debit()
    test_debit_insufficient()
    test_transfer_with_fee()
    test_no_negative_credit()
    print("tx tests ok")
