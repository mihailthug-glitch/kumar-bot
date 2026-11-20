import random
import pytest
import kumar_panther as kp


def eco(balance=0):
    return {"balance": balance}


def dig(e, t, rng):
    kp.start_dig(e, t, 0)
    return kp.finish_dig(e, t + kp.DIG_SECONDS, rng)


def test_dig_takes_seven_seconds():
    e = eco()
    kp.start_dig(e, 1000.0, 3)
    with pytest.raises(kp.PantherError):
        kp.finish_dig(e, 1003.0)
    with pytest.raises(kp.PantherError):
        kp.start_dig(e, 1003.0, 1)          # нельзя копать две норы сразу
    kp.finish_dig(e, 1007.0)                # через 7 секунд результат доступен
    with pytest.raises(kp.PantherError):
        kp.finish_dig(e, 1008.0)            # повторно забрать нельзя


def test_bad_hole_rejected():
    for h in (-1, kp.HOLES, "1", None, True, 1.5):
        with pytest.raises(kp.PantherError):
            kp.start_dig(eco(), 0, h)


def test_chances_are_40_and_15():
    rng, e = random.Random(12345), eco()
    n, out = 40000, {"napas": 0, "item": 0, "nothing": 0}
    t = 0.0
    for _ in range(n):
        out[dig(e, t, rng)["result"]] += 1
        t += 10
    assert abs(out["napas"] / n - 0.40) < 0.012
    assert abs(out["item"] / n - 0.15) < 0.01
    assert abs(out["nothing"] / n - 0.45) < 0.012
    assert e["balance"] == out["napas"] * 100


def test_item_weights_and_prices():
    assert sum(v[3] for v in kp.ITEMS.values()) == 100
    assert min(v[4] for v in kp.ITEMS.values()) >= 100
    names = {v[1].lower() for v in kp.ITEMS.values()}
    for need in ("гарик", "проектор", "мобила", "лего", "фантик от конфеты", "бутыль воды", "крыло самолёта",
                 "жилетка", "пузырь водки", "вентилятор", "тряпка", "банка огурцов", "вялый огурец"):
        assert need in names
    # чем реже — тем дороже
    by_w = sorted(kp.ITEMS.values(), key=lambda v: -v[3])
    assert by_w[0][4] <= by_w[-1][4]


def test_item_goes_to_inventory_and_sells():
    e = eco(50)
    class R:
        def random(self): return 0.05
        def choices(self, ids, weights, k): return ["phone"]
    r = dig(e, 0, R())
    assert r["result"] == "item" and e["panther"]["inv"] == {"phone": 1}
    assert e["balance"] == 50
    s = kp.sell(e, "phone", 1)
    assert s["total"] == 900 and e["balance"] == 950 and e["panther"]["inv"] == {}
    with pytest.raises(kp.PantherError):
        kp.sell(e, "phone", 1)


def test_sell_all_and_validation():
    e = eco()
    e["panther"] = {"inv": {"wrapper": 3, "wing": 1}}
    with pytest.raises(kp.PantherError):
        kp.sell(e, "nope", 1)
    for bad in (0, -5, "x", True, None):
        with pytest.raises(kp.PantherError):
            kp.sell(e, "wrapper", bad)
    assert kp.sell(e, "wrapper", "all")["total"] == 300
    assert kp.sell_all(e)["total"] == 5000
    assert e["balance"] == 5300 and kp.view(e, 0)["inv"] == []
    with pytest.raises(kp.PantherError):
        kp.sell_all(e)


def test_view_resumes_dig():
    e = eco()
    kp.start_dig(e, 100.0, 2)
    v = kp.view(e, 103.0)
    assert v["digging"] and v["dig_hole"] == 2 and abs(v["dig_left"] - 4) < 1e-6
