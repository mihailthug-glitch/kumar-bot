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

# Типы грузов: id -> (label, mult, xp_mult, weight for random)
CARGO_TYPES = [
    ("box", "Обычная коробка", 1.0, 1.0, 55),
    ("fragile", "Хрупкий груз", 1.25, 1.15, 25),
    ("rare", "Редкий заказ", 1.8, 1.4, 12),
    ("hazard", "Опасный груз", 2.2, 1.6, 8),
]

PICK_X, PICK_Z, PICK_RADIUS = -7.0, 4.0, 3.0
DROP_X, DROP_Z, DROP_RADIUS = 5.0, 5.0, 3.4      # зелёная зона «Погрузка»
TRUCK_X, TRUCK_Z, TRUCK_RADIUS = 10.0, 5.0, 2.0  # задние ворота грузовика
ROOM_REWARD = 180             # напасов за каждое «положил» в мультиплеере
MAX_SPEED_ROOM = 9.0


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
                "cargo": str(s.get("cargo_label") or ""),
                "cargo_id": str(s.get("cargo_id") or "box"),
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


    def _roll_cargo(self, s):
        import random
        weights = [c[4] for c in CARGO_TYPES]
        # high streak slightly boosts rare/hazard
        streak = int(s.get("streak", 0))
        if streak >= 10:
            weights = [45, 28, 17, 10]
        elif streak >= 5:
            weights = [50, 27, 15, 8]
        idx = random.choices(range(len(CARGO_TYPES)), weights=weights, k=1)[0]
        cid, label, mult, xp_m, _ = CARGO_TYPES[idx]
        s["cargo_id"] = cid
        s["cargo_label"] = label
        s["cargo_mult"] = mult
        s["cargo_xp_mult"] = xp_m
        return label

    def _roll_event(self, s, reward):
        """Random warehouse events. Returns (reward_delta, message_suffix)."""
        import random
        r = random.random()
        streak = int(s.get("streak", 0))
        if r < 0.04:
            # tip from client
            tip = max(8, int(reward * 0.35))
            return tip, f" · 💵 Чаевые +{tip}"
        if r < 0.07 and streak >= 3:
            # perfect form bonus
            bonus = 12 + min(20, streak)
            return bonus, f" · ⚡ Идеальная форма +{bonus}"
        if r < 0.09:
            # spilled — small loss of reward
            loss = min(reward // 4, 15)
            return -loss, f" · 😬 Рассыпали −{loss}"
        if r < 0.11 and s.get("cargo_id") == "hazard":
            # hazard scare but pay hazard pay
            extra = 20
            return extra, f" · ☢️ Надбавка за риск +{extra}"
        if r < 0.13 and streak > 0 and streak % 10 == 0:
            mega = 50 + streak * 2
            return mega, f" · 🔥 Серия x{streak}! Бонус +{mega}"
        return 0, ""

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
            label = self._roll_cargo(s)
            return {"msg": f"🟢 Смена началась! Первый заказ: {label}.", "kind": "win"}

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
            cargo_mult = float(s.get("cargo_mult") or 1.0)
            cargo_xp = float(s.get("cargo_xp_mult") or 1.0)
            cargo_label = str(s.get("cargo_label") or "Заказ")
            reward = int(reward * cargo_mult)
            try:
                priv = self.B.privilege_multipliers(economy)
                reward = int(reward * priv.get("farm", 1.0))
                if priv.get("status_label") == "god":
                    reward = max(reward, 200)
                xp_gain = int(12 * cargo_xp * priv.get("xp", 1.0))
            except Exception:
                xp_gain = int(12 * cargo_xp)
            ev_delta, ev_msg = self._roll_event(s, reward)
            reward = max(1, reward + ev_delta)
            # milestone: every 5 streak
            if int(s["streak"]) > 0 and int(s["streak"]) % 5 == 0:
                mile = 15 + int(s["streak"])
                reward += mile
                ev_msg += f" · 🎯 Рубеж x{s['streak']} +{mile}"
            try:
                from kumar_tx import credit
                credit(economy, reward, reason=f"Склад: {cargo_label}", now=now)
            except Exception:
                economy["balance"] = int(economy.get("balance", 0)) + reward
            # heat reduction for honest work
            heat = int(economy.get("wanted", 0) or 0)
            if heat > 0 and reward > 0:
                economy["wanted"] = max(0, heat - 1)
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
            next_label = self._roll_cargo(s)
            msg = f"✅ {cargo_label}: +{reward} 🚬 · +{xp_gain} XP · серия x{s['streak']}{ev_msg}\n📦 Далее: {next_label}"
            return {"msg": msg, "kind": "win", "reward": reward, "streak": int(s["streak"]), "cargo": cargo_label, "next_cargo": next_label}

        raise WarehouseError("Неизвестное действие склада.")


# ---------------------------------------------------------------------------
# Склад вдвоём: одна коробка на двоих.
#   роль «pick» — забирает коробку с приёмки и кладёт на погрузку (+180);
#   роль «load» — забирает с погрузки и кладёт в грузовик (+180).
# Пока коробка не загружена в грузовик, новую с приёмки взять нельзя.
# ---------------------------------------------------------------------------
ROLE_PICK = "pick"
ROLE_LOAD = "load"


class WarehouseRoom:
    """Общее состояние смены комнаты: позиции, роли, одна коробка."""

    def __init__(self):
        self.box = "pickup"      # pickup | carried_pick | staged | carried_load
        self.holder = 0
        self.pos: dict[int, dict] = {}   # uid -> {"x","z","ts"}
        self.count: dict[int, int] = {}  # сколько раз положил

    def _sync(self, players):
        players = [int(p) for p in players]
        for uid in list(self.pos):
            if uid not in players:
                del self.pos[uid]
        if self.holder and self.holder not in players:
            # напарник вышел с коробкой в руках — возвращаем её на место
            self.box = "pickup" if self.box == "carried_pick" else "staged"
            self.holder = 0

    def role(self, uid, players):
        # Роль по порядку входа: первый в комнате — приёмка, второй — погрузка.
        # Так роли не зависят от того, кто первым открыл склад.
        players = [int(p) for p in players]
        return ROLE_PICK if players and players[0] == int(uid) else ROLE_LOAD

    def move(self, uid, x, z, now):
        try:
            x, z = float(x), float(z)
        except (TypeError, ValueError):
            raise WarehouseError("Некорректные координаты.")
        if not (x == x and z == z) or not (-12 <= x <= 12 and -9 <= z <= 9):
            raise WarehouseError("Ты вышел за пределы склада.")
        prev = self.pos.get(uid)
        if prev:
            elapsed = max(0.0, now - prev["ts"])
            dist = ((x - prev["x"]) ** 2 + (z - prev["z"]) ** 2) ** 0.5
            if dist > MAX_SPEED_ROOM * elapsed + MOVE_SLACK:
                raise WarehouseError("Слишком быстрое перемещение.")
        self.pos[uid] = {"x": x, "z": z, "ts": now}

    @staticmethod
    def _near(p, x, z, r):
        return ((p["x"] - x) ** 2 + (p["z"] - z) ** 2) ** 0.5 <= r

    def act(self, uid, action, players, now):
        """Возвращает (награда, сообщение). Награда начисляется только на «положил»."""
        self._sync(players)
        role = self.role(uid, players)
        p = self.pos.get(uid)
        if not p:
            raise WarehouseError("Подвигайся, чтобы напарник видел, где ты.")

        if action == "take":
            if role == ROLE_PICK:
                if self.box != "pickup":
                    raise WarehouseError("Коробка ещё в работе. Жди, пока её загрузят в грузовик.")
                if not self._near(p, PICK_X, PICK_Z, PICK_RADIUS):
                    raise WarehouseError("Подойди вплотную к коробке у приёмки.")
                self.box, self.holder = "carried_pick", uid
                return 0, "📦 Коробка у тебя! Неси на погрузку."
            if self.box != "staged":
                raise WarehouseError("На погрузке пока нет коробки.")
            if not self._near(p, DROP_X, DROP_Z, DROP_RADIUS):
                raise WarehouseError("Подойди к зелёной зоне погрузки.")
            self.box, self.holder = "carried_load", uid
            return 0, "📦 Забрал с погрузки. Неси к грузовику."

        if action == "put":
            if self.holder != uid:
                raise WarehouseError("Коробка сейчас не у тебя.")
            if role == ROLE_PICK:
                if self.box != "carried_pick":
                    raise WarehouseError("Коробка уже на погрузке.")
                if not self._near(p, DROP_X, DROP_Z, DROP_RADIUS):
                    raise WarehouseError("Неси коробку на зелёную зону погрузки.")
                self.box, self.holder = "staged", 0
                self._count(uid)
                return ROOM_REWARD, f"✅ Коробка на погрузке! +{ROOM_REWARD} 🚬 Напарник забирает."
            if self.box != "carried_load":
                raise WarehouseError("Коробка сейчас не у тебя.")
            if not self._near(p, TRUCK_X, TRUCK_Z, TRUCK_RADIUS):
                raise WarehouseError("Загрузи коробку в грузовик.")
            self.box, self.holder = "pickup", 0
            self._count(uid)
            return ROOM_REWARD, f"🚚 В грузовике! +{ROOM_REWARD} 🚬 Можно брать новую коробку."

        raise WarehouseError("Неизвестное действие склада.")

    def _count(self, uid):
        self.count[uid] = self.count.get(uid, 0) + 1

    def view(self, uid, players):
        self._sync(players)
        role = self.role(uid, players)
        mine = self.pos.get(uid) or {"x": START_X, "z": START_Z}
        partner = None
        for other in players:
            if int(other) != uid:
                op = self.pos.get(int(other)) or {"x": START_X, "z": START_Z}
                partner = {"uid": int(other), "x": op["x"], "z": op["z"],
                           "role": self.role(int(other), players),
                           "holding": self.holder == int(other)}
        return {
            "role": role, "box": self.box, "holding": self.holder == uid,
            "me": {"x": mine["x"], "z": mine["z"]},
            "partner": partner, "done": int(self.count.get(uid, 0)),
        }
