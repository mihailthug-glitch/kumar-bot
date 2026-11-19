"""Склад Кумара: серверная логика смен, заказов и наград напасами."""
from __future__ import annotations

import uuid
from datetime import datetime


BASE_REWARD = 22
SHIFT_SECONDS = 30 * 60
MIN_PICK_SECONDS = 1
MIN_DELIVERY_SECONDS = 4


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
            "pos_x": 0.0, "pos_z": 4.0, "pos_ts": self.now,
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

    def act(self, uid, economy, action, order_id="", x=None, z=None):
        supplied_order = str(order_id or "")
        body_x, body_z = x, z
        s = self._state(uid)
        now = self.now

        if action == "start":
            if self._active(s):
                raise WarehouseError("Смена уже идёт.")
            s["shift_end"] = now + SHIFT_SECONDS
            s["stage"] = "pickup"
            s["order_id"] = uuid.uuid4().hex[:12]
            s["picked_ts"] = 0
            s["pos_x"], s["pos_z"], s["pos_ts"] = 0.0, 4.0, now
            return {"msg": "🟢 Смена началась! Забирай первую коробку.", "kind": "win"}

        if not self._active(s):
            raise WarehouseError("Сначала начни смену.")

        # Movement is server-validated: a client cannot teleport to a parcel or dock.
        if action == "move":
            try:
                x, z = float(body_x), float(body_z)
            except (NameError, TypeError, ValueError):
                raise WarehouseError("Некорректные координаты.")
            if not (-12 <= x <= 12 and -9 <= z <= 9):
                raise WarehouseError("Ты вышел за пределы склада.")
            elapsed = max(0.0, now - float(s.get("pos_ts", now)))
            distance = ((x-float(s.get("pos_x", 0)))**2 + (z-float(s.get("pos_z", 4)))**2)**0.5
            if distance > 9.0 * elapsed + 1.25:
                raise WarehouseError("Слишком быстрое перемещение.")
            s["pos_x"], s["pos_z"], s["pos_ts"] = x, z, now
            return {"kind": "ok"}

        # Each mutating request must identify the current server-issued order.
        # This makes retries/stale requests harmless and prevents duplicate payouts.
        if action in ("pick", "deliver"):
            if not supplied_order or supplied_order != str(s.get("order_id", "")):
                raise WarehouseError("Заказ уже изменился или запрос устарел. Обнови склад.")
            if supplied_order == str(s.get("last_completed_order_id", "")):
                raise WarehouseError("Этот заказ уже оплачен.")

        if action == "pick":
            if ((float(s.get("pos_x", 0))+7)**2 + (float(s.get("pos_z", 4))-4)**2)**0.5 > 2.5:
                raise WarehouseError("Подойди вплотную к коробке у зоны приёмки.")
            if s["stage"] != "pickup":
                raise WarehouseError("Сначала заверши текущий этап заказа.")
            s["stage"] = "deliver"
            s["picked_ts"] = now
            return {"msg": "📦 Коробка у тебя! Доставь её в зелёную зону.", "kind": "ok"}

        if action == "deliver":
            if ((float(s.get("pos_x", 0))-8)**2 + (float(s.get("pos_z", 4))-5)**2)**0.5 > 3.4:
                raise WarehouseError("Доберись до зелёной зоны отгрузки.")
            if s["stage"] != "deliver":
                raise WarehouseError("Сначала забери коробку.")
            if now - float(s.get("picked_ts", 0)) < MIN_DELIVERY_SECONDS:
                raise WarehouseError("Не торопись: доставь коробку до зоны отгрузки.")
            if now - float(s.get("last_order_ts", 0)) < MIN_PICK_SECONDS and s.get("last_order_ts"):
                raise WarehouseError("Слишком быстро. Продолжай играть в обычном темпе.")
            # No daily cap or stamina wall: active play is the earning loop.
            # Reward scales through speed, clean consecutive orders and progression.
            order_seconds = max(0.0, now - float(s.get("picked_ts", now)))
            s["streak"] = int(s.get("streak", 0)) + 1
            s["best_streak"] = max(int(s.get("best_streak", 0)), int(s["streak"]))
            speed_bonus = 8 if order_seconds <= 10 else 5 if order_seconds <= 15 else 2 if order_seconds <= 22 else 0
            combo_bonus = min(10, int(s["streak"]) // 2)
            level_bonus = min(5, max(0, (int(s["level"]) - 1) // 2))
            reward = BASE_REWARD + speed_bonus + combo_bonus + level_bonus
            economy["balance"] = int(economy.get("balance", 0)) + reward
            s["daily_earned"] = int(s.get("daily_earned", 0)) + reward
            s["orders_done"] = int(s["orders_done"]) + 1
            s["xp"] = int(s["xp"]) + 12
            while int(s["xp"]) >= int(s["level"]) * 100:
                s["xp"] = int(s["xp"]) - int(s["level"]) * 100
                s["level"] = int(s["level"]) + 1
            s["last_reward"] = reward
            s["last_completed_order_id"] = str(s.get("order_id", ""))
            s["last_order_ts"] = now
            s["stage"] = "pickup"
            s["order_id"] = uuid.uuid4().hex[:12]
            s["picked_ts"] = 0
            msg = f"✅ Заказ выполнен! +{reward} напасов · +12 XP · серия x{s['streak']}."
            return {"msg": msg, "kind": "win", "reward": reward, "streak": int(s["streak"])}

        raise WarehouseError("Неизвестное действие склада.")
