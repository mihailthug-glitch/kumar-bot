"""Склад Кумара: серверная логика смен, заказов и наград напасами."""
from __future__ import annotations

import uuid
from datetime import datetime


# Экономика: при нормальной активной игре (цикл «забрал → довёз → вернулся» ~9–12 с)
# выходит ~200–300 напасов в минуту. Потолок для ботов задаёт MIN_CYCLE_SECONDS.
BASE_REWARD = 28
SHIFT_SECONDS = 30 * 60
MIN_CYCLE_SECONDS = 7       # минимум между выдачей заказа и его оплатой
MIN_DELIVERY_SECONDS = 2    # минимум между «забрал» и «доставил»
STREAK_TIMEOUT = 25         # дольше этого серия сбрасывается
MAX_SPEED = 9.0             # единиц в секунду (клиент бегает ~6)
MOVE_SLACK = 0.8
START_X, START_Z = 6.0, 5.0  # смена начинается в зоне отгрузки
PICK_X, PICK_Z, PICK_RADIUS = -7.0, 4.0, 3.0
DROP_X, DROP_Z, DROP_RADIUS = 8.0, 5.0, 3.8


class WarehouseError(ValueError):
    pass


class Warehouse:
    def __init__(self, bot):
        self.B = bot

    @property
    def now(self):
        return self.B.now_local().timestamp()

    def _day_key(self):
        return self.B.now_local().date().isoformat()

    def _state(self, uid):
        root = self.B.get_global_data().setdefault("warehouse", {"users": {}})
        users = root.setdefault("users", {})
        state = users.setdefault(str(int(uid)), {})
        defaults = {
            "level": 1, "xp": 0, "orders_done": 0, "shift_end": 0,
            "energy": 999999, "energy_ts": self.now, "daily_key": self._day_key(),
            "daily_earned": 0, "streak": 0, "best_streak": 0, "stage": "idle", "order_id": "", "picked_ts": 0,
            "last_order_ts": 0, "last_reward": 0, "last_completed_order_id": "",
            "pos_x": START_X, "pos_z": START_Z, "pos_ts": self.now, "order_ts": 0,
        }
        for key, value in defaults.items():
            state.setdefault(key, value)
        if state.get("daily_key") != self._day_key():
            state["daily_key"] = self._day_key()
            state["daily_earned"] = 0
        return state

    def _active(self, state):
        return float(state.get("shift_end", 0)) > self.now

    def view(self, uid, economy):
        s = self._state(uid)
        return {
            "warehouse": {
                "level": int(s["level"]), "xp": int(s["xp"]),
                "xp_next": int(s["level"]) * 100,
                "orders_done": int(s["orders_done"]),
                "shift_end": int(s["shift_end"]), "shift_active": self._active(s),
                "streak": int(s["streak"]), "best_streak": int(s["best_streak"]),
                "daily_earned": int(s["daily_earned"]), "daily_cap": 0,
                "stage": s["stage"], "order_id": s["order_id"],
                "last_reward": int(s["last_reward"]),
                "balance": int(economy.get("balance", 0)),
                "now": int(self.now),
                "pos_x": float(s["pos_x"]), "pos_z": float(s["pos_z"]),
                "message": self._message(s),
            }
        }

    def _message(self, s):
        if not self._active(s):
            return "Смена закончилась. Начни новую, чтобы продолжить."
        if s["stage"] == "pickup":
            return "Найди коробку у зоны приёмки и забери её."
        if s["stage"] == "deliver":
            return "Отнеси коробку к зелёной зоне отгрузки."
        return "Смена идёт. Готов к следующему заказу."

    def _apply_move(self, s, now, x, z):
        try:
            x, z = float(x), float(z)
        except (TypeError, ValueError):
            raise WarehouseError("Некорректные координаты.")
        if not (x == x and z == z) or not (-12 <= x <= 12 and -9 <= z <= 9):
            raise WarehouseError("Ты вышел за пределы склада.")
        elapsed = max(0.0, now - float(s.get("pos_ts", now)))
        distance = ((x - float(s.get("pos_x", START_X))) ** 2 + (z - float(s.get("pos_z", START_Z))) ** 2) ** 0.5
        if distance > MAX_SPEED * elapsed + MOVE_SLACK:
            raise WarehouseError("Слишком быстрое перемещение.")
        s["pos_x"], s["pos_z"], s["pos_ts"] = x, z, now

    def act(self, uid, economy, action, order_id="", x=None, z=None):
        supplied_order = str(order_id or "")
        s = self._state(uid)
        now = self.now

        if action == "start":
            if self._active(s):
                raise WarehouseError("Смена уже идёт.")
            s["shift_end"] = now + SHIFT_SECONDS
            s["stage"] = "pickup"
            s["order_id"] = uuid.uuid4().hex[:12]
            s["order_ts"] = now
            s["picked_ts"] = 0
            s["streak"] = 0
            s["pos_x"], s["pos_z"], s["pos_ts"] = START_X, START_Z, now
            return {"msg": "🟢 Смена началась! Беги к коробке у приёмки.", "kind": "win"}

        if not self._active(s):
            raise WarehouseError("Сначала начни смену.")

        # Позиция проверяется сервером (нельзя телепортироваться). Клиент шлёт её и с
        # самим действием, поэтому «последний шаг» перед подбором не теряется.
        if action == "move":
            self._apply_move(s, now, x, z)
            return {"kind": "ok"}
        if x is not None and z is not None:
            self._apply_move(s, now, x, z)

        # Каждое действие привязано к текущему заказу: повторы и устаревшие запросы безвредны.
        if action in ("pick", "deliver"):
            if not supplied_order or supplied_order != str(s.get("order_id", "")):
                raise WarehouseError("Заказ уже изменился или запрос устарел. Обнови склад.")
            if supplied_order == str(s.get("last_completed_order_id", "")):
                raise WarehouseError("Этот заказ уже оплачен.")

        if action == "pick":
            if s["stage"] != "pickup":
                raise WarehouseError("Сначала заверши текущий этап заказа.")
            if ((float(s["pos_x"]) - PICK_X) ** 2 + (float(s["pos_z"]) - PICK_Z) ** 2) ** 0.5 > PICK_RADIUS:
                raise WarehouseError("Подойди вплотную к коробке у зоны приёмки.")
            s["stage"] = "deliver"
            s["picked_ts"] = now
            return {"msg": "📦 Коробка у тебя! Неси в зелёную зону.", "kind": "ok"}

        if action == "deliver":
            if s["stage"] != "deliver":
                raise WarehouseError("Сначала забери коробку.")
            if ((float(s["pos_x"]) - DROP_X) ** 2 + (float(s["pos_z"]) - DROP_Z) ** 2) ** 0.5 > DROP_RADIUS:
                raise WarehouseError("Доберись до зелёной зоны отгрузки.")
            if now - float(s.get("picked_ts", 0)) < MIN_DELIVERY_SECONDS:
                raise WarehouseError("Слишком быстро, коробка ещё в руках.")
            cycle = now - float(s.get("order_ts") or s.get("picked_ts") or now)
            if cycle < MIN_CYCLE_SECONDS:
                raise WarehouseError("Слишком быстро. Нажми ещё раз через секунду.")
            # Без дневного лимита и энергии: доход даёт активная игра.
            # Награда = база + скорость полного цикла + серия + уровень.
            if cycle > STREAK_TIMEOUT:
                s["streak"] = 0
            s["streak"] = int(s.get("streak", 0)) + 1
            s["best_streak"] = max(int(s.get("best_streak", 0)), int(s["streak"]))
            speed_bonus = 6 if cycle <= 10 else 3 if cycle <= 14 else 0
            combo_bonus = min(6, int(s["streak"]) // 2)
            level_bonus = min(4, max(0, (int(s["level"]) - 1) // 2))
            reward = BASE_REWARD + speed_bonus + combo_bonus + level_bonus
            try:
                priv = self.B.privilege_multipliers(economy)
                reward = int(reward * priv.get("farm", 1.0))
                if priv.get("status_label") == "god":
                    reward = max(reward, 200)
                xp_gain = int(12 * priv.get("xp", 1.0))
            except Exception:
                xp_gain = 12
            economy["balance"] = int(economy.get("balance", 0)) + reward
            s["daily_earned"] = int(s.get("daily_earned", 0)) + reward
            s["orders_done"] = int(s["orders_done"]) + 1
            s["xp"] = int(s["xp"]) + xp_gain
            while int(s["xp"]) >= int(s["level"]) * 100:
                s["xp"] = int(s["xp"]) - int(s["level"]) * 100
                s["level"] = int(s["level"]) + 1
            s["last_reward"] = reward
            s["last_completed_order_id"] = str(s.get("order_id", ""))
            s["last_order_ts"] = now
            s["stage"] = "pickup"
            s["order_id"] = uuid.uuid4().hex[:12]
            s["order_ts"] = now
            s["picked_ts"] = 0
            msg = f"✅ +{reward} напасов · +{xp_gain} XP · серия x{s['streak']}"
            return {"msg": msg, "kind": "win", "reward": reward, "streak": int(s["streak"])}

        raise WarehouseError("Неизвестное действие склада.")
