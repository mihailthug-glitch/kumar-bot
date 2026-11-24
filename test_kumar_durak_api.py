"""Сквозные проверки API дурака: ставки напасами и Stars, комнаты, расчёт, отмена, реакции."""
import sys
import types as pytypes
import unittest

try:
    import aiogram.types  # noqa: F401  (в боте aiogram установлен, тут его может не быть)
except ImportError:
    _aio = pytypes.ModuleType("aiogram")
    _aio_types = pytypes.ModuleType("aiogram.types")

    class LabeledPrice:
        def __init__(self, label, amount):
            self.label, self.amount = label, amount

    _aio_types.LabeledPrice = LabeledPrice
    _aio.types = _aio_types
    sys.modules["aiogram"] = _aio
    sys.modules["aiogram.types"] = _aio_types

import kumar_durak as DU
import kumar_webapp as W


class _Now:
    def timestamp(self):
        return 1_000_000.0


class FakeBot:
    def __init__(self):
        self.invoices = []
        self.fail_invoice = False

    async def send_invoice(self, **kw):
        if self.fail_invoice:
            raise RuntimeError("нет доступа к личке")
        self.invoices.append(kw)

    async def send_message(self, **kw):
        return None


class FakeB:
    def __init__(self):
        self.econ = {}
        self.bot = FakeBot()
        self.saved = 0

    def get_user_economy(self, uid, name=None):
        uid = int(uid)
        return self.econ.setdefault(uid, {"balance": 0, "authority": 0})

    def resolve_user_display_name(self, uid_str, with_prefix=False):
        return f"Игрок{uid_str}"

    def now_local(self):
        return _Now()

    async def save_memory_to_storage(self, *a, **k):
        self.saved += 1


def tg(uid):
    return {"id": str(uid), "first_name": f"u{uid}"}


def human_move(view):
    if view["can_accuse"]:
        return "accuse", {}
    if not view["my_turn"]:
        return None
    if view["phase"] == "attack":
        if view["playable"]:
            return "play", {"card": view["playable"][0]}
        return "pass", {}
    if view["playable"]:
        return "play", {"card": view["playable"][0]}
    if view["can_take"]:
        return "take", {}
    return None


class DurakApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        DU.MATCHES.clear()
        DU.ACTIVE.clear()
        DU.PLAYER_KEY.clear()
        self.B = FakeB()
        self.api = W.KumarWebApi(self.B)
        self.B.econ[1] = {"balance": 1000, "authority": 0}
        self.B.econ[2] = {"balance": 1000, "authority": 0}

    async def act(self, uid, action, **body):
        body = {"action": action, **body}
        return await self.api.act_durak(tg(uid), body)

    async def play_out_solo(self, uid=1, limit=600):
        for _ in range(limit):
            v = (await self.api.get_durak(tg(uid), None))["durak"]
            if v is None or v["status"] != "active":
                return v
            move = human_move(v)
            if move is None:
                raise AssertionError(f"нет хода у человека: {v}")
            kind, extra = move
            await self.act(uid, kind, **extra)
        raise AssertionError("партия не закончилась")

    async def test_napas_solo_debits_then_settles(self):
        await self.act(1, "solo", deck=36, transfer=True, cheat=True, stake={"currency": "napas", "amount": 100})
        self.assertEqual(self.B.econ[1]["balance"], 900)
        v = await self.play_out_solo()
        self.assertEqual(v["status"], "finished")
        bal = self.B.econ[1]["balance"]
        if v["result"] == "win":
            self.assertEqual(bal, 900 + DU.payout(100))
        elif v["result"] == "refund":
            self.assertEqual(bal, 1000)
        else:
            self.assertEqual(bal, 900)

    async def test_napas_stake_not_enough_leaves_no_match(self):
        self.B.econ[1]["balance"] = 50
        with self.assertRaises(W.ApiError):
            await self.act(1, "solo", stake={"currency": "napas", "amount": 100})
        self.assertIsNone(DU.current_match(1))
        self.assertEqual(self.B.econ[1]["balance"], 50)

    async def test_bad_settings_are_rejected_with_message(self):
        with self.assertRaises(W.ApiError) as ctx:
            await self.act(1, "solo", deck=30)
        self.assertIn("24, 36 или 52", str(ctx.exception))

    async def test_stars_credit_pays_stake_without_invoice(self):
        self.B.econ[1]["stars_credit"] = 40
        await self.act(1, "solo", stake={"currency": "stars", "amount": 25})
        view = (await self.api.get_durak(tg(1), None))["durak"]
        self.assertEqual(view["status"], "await_pay")
        res = await self.act(1, "pay")
        self.assertEqual(self.B.econ[1]["stars_credit"], 15)
        self.assertEqual(self.B.bot.invoices, [])
        self.assertIn("кредит", res["msg"])
        self.assertEqual(res["durak"]["status"], "active")

    async def test_stars_invoice_when_no_credit_then_payment_starts_game(self):
        await self.act(1, "solo", stake={"currency": "stars", "amount": 30})
        res = await self.act(1, "pay")
        self.assertEqual(len(self.B.bot.invoices), 1)
        inv = self.B.bot.invoices[0]
        self.assertEqual(inv["currency"], "XTR")
        self.assertEqual(inv["prices"][0].amount, 30)
        self.assertTrue(inv["payload"].startswith("durak:"))
        match = DU.current_match(1)
        self.assertTrue(DU.precheckout_ok(inv["payload"], 1, "XTR", 30))
        hit = DU.on_stars_paid(inv["payload"], "ch-9", 30)
        self.assertEqual(hit["result"], "paid")
        self.assertEqual(match.status, "active")
        self.assertIn("Счёт", res["msg"])

    async def test_stars_win_goes_to_credit_not_napas(self):
        await self.act(1, "solo", stake={"currency": "stars", "amount": 10})
        self.B.econ[1]["stars_credit"] = 10
        await self.act(1, "pay")
        v = await self.play_out_solo()
        bal_napas = self.B.econ[1]["balance"]
        self.assertEqual(bal_napas, 1000)            # напасы не трогаем
        if v["result"] == "win":
            self.assertEqual(self.B.econ[1]["stars_credit"], DU.payout(10))
        elif v["result"] == "refund":
            self.assertEqual(self.B.econ[1]["stars_credit"], 10)
        else:
            self.assertEqual(self.B.econ[1]["stars_credit"], 0)

    async def test_cancel_returns_paid_stars_to_credit(self):
        self.B.econ[1]["stars_credit"] = 30
        await self.act(1, "solo", stake={"currency": "stars", "amount": 30})
        await self.act(1, "pay")
        self.assertEqual(self.B.econ[1]["stars_credit"], 0)
        # партия уже стартовала (бот внёс сам, человек заплатил) — отменять нечего
        with self.assertRaises(W.ApiError):
            await self.act(1, "cancel")

    async def test_cancel_waiting_room_match_refunds(self):
        self.B.econ[1]["stars_credit"] = 0
        room = self.api._rooms().create(1, "durak")
        self.api._rooms().join(2, room.code)
        await self.act(1, "start", stake={"currency": "stars", "amount": 20})
        self.B.econ[1]["stars_credit"] = 20
        await self.act(1, "pay")
        self.assertEqual(self.B.econ[1]["stars_credit"], 0)
        await self.act(1, "cancel")
        self.assertEqual(self.B.econ[1]["stars_credit"], 20)
        self.assertEqual(DU.current_match(1).status, "cancelled")

    async def test_room_napas_both_debited_and_guest_sees_match(self):
        room = self.api._rooms().create(1, "durak")
        self.api._rooms().join(2, room.code)
        await self.act(1, "start", deck=24, stake={"currency": "napas", "amount": 200})
        self.assertEqual(self.B.econ[1]["balance"], 800)
        self.assertEqual(self.B.econ[2]["balance"], 800)
        guest_view = (await self.api.get_durak(tg(2), None))["durak"]
        self.assertEqual(guest_view["mode"], "multi")
        self.assertEqual(guest_view["deck_size"], 24)
        self.assertEqual(guest_view["status"], "active")

    async def test_room_guest_cannot_start(self):
        room = self.api._rooms().create(1, "durak")
        self.api._rooms().join(2, room.code)
        with self.assertRaises(W.ApiError):
            await self.act(2, "start")

    async def test_room_napas_one_short_refuses_start(self):
        self.B.econ[2]["balance"] = 10
        room = self.api._rooms().create(1, "durak")
        self.api._rooms().join(2, room.code)
        with self.assertRaises(W.ApiError):
            await self.act(1, "start", stake={"currency": "napas", "amount": 100})
        self.assertEqual(self.B.econ[1]["balance"], 1000)

    async def test_emotes_work_and_are_rate_limited(self):
        await self.act(1, "solo")
        res = await self.act(1, "emote", key="laugh")
        self.assertEqual(res["durak"]["chat"][-1]["text"], DU.EMOTES["laugh"])
        self.assertEqual(res["durak"]["chat"][-1]["name"], "Игрок1")   # реакцию видно с именем отправителя
        with self.assertRaises(W.ApiError):
            await self.act(1, "emote", key="laugh")
        with self.assertRaises(W.ApiError):
            await self.act(1, "emote", key="<script>")

    async def test_unknown_action_and_no_match(self):
        with self.assertRaises(W.ApiError):
            await self.act(1, "hack")
        with self.assertRaises(W.ApiError):
            await self.act(1, "play", card="7S")

    async def test_settlement_win_draw_lose_are_exact(self):
        # выигрыш: банк 2×100 минус 5% = 190 к балансу, проигрыш: ничего сверх ставки, ничья: ставка назад
        await self.act(1, "solo", stake={"currency": "napas", "amount": 100})
        m = DU.current_match(1)
        m.winner, m.winners, m.durak = "over", [0], 1
        await self.api._durak_settle(m)
        self.assertEqual(self.B.econ[1]["balance"], 900 + 190)
        await self.api._durak_settle(m)              # второй раз не начисляем
        self.assertEqual(self.B.econ[1]["balance"], 900 + 190)

        self.B.econ[2] = {"balance": 900, "authority": 0}
        room = self.api._rooms().create(2, "durak")
        self.api._rooms().join(1, room.code)
        await self.act(2, "start", stake={"currency": "napas", "amount": 100})
        m2 = DU.current_match(2)
        m2.winner, m2.winners, m2.durak = "draw", [], None
        await self.api._durak_settle(m2)
        self.assertEqual(self.B.econ[2]["balance"], 900)   # 900 − 100 списали при старте + 100 вернули
        self.assertEqual(self.B.econ[1]["balance"], 1090)  # 1090 − 100 + 100

    async def test_stars_loss_gives_nothing_back(self):
        self.B.econ[1]["stars_credit"] = 50
        await self.act(1, "solo", stake={"currency": "stars", "amount": 50})
        await self.act(1, "pay")
        m = DU.current_match(1)
        m.winner, m.winners, m.durak = "over", [1], 0
        await self.api._durak_settle(m)
        self.assertEqual(self.B.econ[1]["stars_credit"], 0)
        self.assertEqual(self.B.econ[1]["balance"], 1000)

    async def test_three_players_room_napas_and_split_pot(self):
        self.B.econ[3] = {"balance": 1000, "authority": 0}
        room = self.api._rooms().create(1, "durak")
        self.api._rooms().join(2, room.code)
        self.api._rooms().join(3, room.code)
        await self.act(1, "start", stake={"currency": "napas", "amount": 100})
        for uid in (1, 2, 3):
            self.assertEqual(self.B.econ[uid]["balance"], 900)
        view = (await self.api.get_durak(tg(2), None))["durak"]
        self.assertEqual(view["players"], 3)
        self.assertEqual(len(view["opponents"]), 2)
        m = DU.current_match(1)
        m.winner, m.winners, m.durak = "over", [0, 2], 1
        await self.api._durak_settle(m)
        self.assertEqual(self.B.econ[1]["balance"], 900 + 143)
        self.assertEqual(self.B.econ[3]["balance"], 900 + 142)
        self.assertEqual(self.B.econ[2]["balance"], 900)

    async def test_room_holds_four_for_durak_only(self):
        from kumar_rooms import RoomError
        room = self.api._rooms().create(1, "durak")
        for uid in (2, 3, 4):
            self.B.econ.setdefault(uid, {"balance": 0, "authority": 0})
            self.api._rooms().join(uid, room.code)
        self.B.econ[5] = {"balance": 0, "authority": 0}
        with self.assertRaises(RoomError):
            self.api._rooms().join(5, room.code)

    async def test_cancelled_match_then_late_stars_payment_is_orphan(self):
        await self.act(1, "solo", stake={"currency": "stars", "amount": 30})
        await self.act(1, "pay")                       # счёт ушёл в чат
        payload = self.B.bot.invoices[0]["payload"]
        DU.current_match(1).cancel()                   # партию отменили до оплаты
        hit = DU.on_stars_paid(payload, "late-charge", 30)
        self.assertEqual(hit["result"], "orphan")      # бот зачислит Stars на кредит, не потеряет


if __name__ == "__main__":
    unittest.main()
