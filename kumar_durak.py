"""Дурак на двоих: колоды 24 / 36 / 52, режимы «переводной» и «шулер», реакции и ставки.

Чистая логика без Telegram и HTTP, тестируется отдельно. Все ходы проверяет сервер;
клиент получает только то, что видит его игрок (рубашки соперника скрыты).

Правила (1 на 1):
- Колода: 24 (9..туз), 36 (6..туз) или 52 (2..туз). Козырь — нижняя карта колоды, её берут последней.
- По 6 карт. Первым ходит владелец младшего козыря (козырей нет — случайно).
- Атака: первая карта любая; дальше — только ранги, уже лежащие на столе.
  Атак не больше min(6, карт у защищающегося в начале хода).
- Защита: карта той же масти старше или козырь на некозырную карту.
- «Беру»: защищающийся забирает стол, атакующий ходит снова.
- «Бито»: атакующий завершает ход, когда всё побито; защищающийся становится атакующим.
- Режим «переводной»: защищающийся, пока ничего не побито, кладёт карту того же ранга и переводит
  атаку: он становится атакующим, а прежний атакующий — защищающимся.
- Режим «шулер»: один раз за партию игрок может положить неправильную карту рубашкой.
  Соперник может поймать её действием accuse, пока сам не сделал ход: шулер забирает весь стол,
  ловивший ходит первым. Не поймал — карта остаётся на столе как есть.
- Конец: колода пуста. Игрок без карт вышел. Остался с картами — дурак. Оба без карт — ничья.
- Ставка: каждая сторона вносит одну и ту же сумму, победитель получает банк минус комиссия.
  Ставка против бота: бот «вносит» сумму из казны, поэтому выигрыш возможен и против бота.
"""
from __future__ import annotations

import random
import time
import uuid

DECK_SIZES = (24, 36, 52)
RANKS = ("2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A")
RANK_VALUE = {r: i + 2 for i, r in enumerate(RANKS)}
MIN_RANK_VALUE = {24: 9, 36: 6, 52: 2}
SUITS = ("S", "H", "D", "C")
SUIT_SYMBOL = {"S": "♠", "H": "♥", "D": "♦", "C": "♣"}
HAND_SIZE = 6
MAX_ATTACKS = 6
FEE_PERCENT = 5
EMOTE_COOLDOWN = 2.0
CHAT_KEEP = 30
LOG_KEEP = 40
BOT_CATCH_CHANCE = 0.5
BOT_CHEAT_CHANCE = 0.08
BOT_TRANSFER_CHANCE = 0.5
MATCH_KEEP_SECONDS = 3600
STAKE_LIMITS = {"napas": (10, 1_000_000), "stars": (1, 1_000)}

EMOTES = {
    "laugh": "😂", "heart": "❤️", "fire": "🔥", "cool": "😎", "clown": "🤡",
    "angry": "😡", "cry": "😭", "clap": "👏", "yawn": "🥱",
    "mock": "😏 Ну ты и дурак", "bye": "👋 Бывает", "gg": "🤝 GG",
}


class DurakError(Exception):
    """Понятная пользователю ошибка (текст уходит в интерфейс)."""


# ----- настройки и карты ----------------------------------------------------

def normalize_deck(raw) -> int:
    try:
        size = int(raw)
    except (TypeError, ValueError):
        raise DurakError("Колода: 24, 36 или 52 карты.")
    if size not in DECK_SIZES:
        raise DurakError("Колода: 24, 36 или 52 карты.")
    return size


def normalize_stake(raw) -> dict | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, dict):
        raise DurakError("Ставка указана неверно.")
    currency = str(raw.get("currency") or "")
    if currency not in STAKE_LIMITS:
        raise DurakError("Ставка: напасы или Telegram Stars.")
    try:
        amount = int(raw.get("amount"))
    except (TypeError, ValueError):
        raise DurakError("Ставка должна быть целым числом.")
    low, high = STAKE_LIMITS[currency]
    if amount < low or amount > high:
        raise DurakError(f"Ставка от {low} до {high} {'напасов' if currency == 'napas' else '⭐'}.")
    return {"currency": currency, "amount": amount}


def rank_of(code: str) -> str:
    return code[:-1]


def suit_of(code: str) -> str:
    return code[-1]


def value(code: str) -> int:
    return RANK_VALUE[code[:-1]]


def show(code: str) -> str:
    return f"{rank_of(code)}{SUIT_SYMBOL.get(suit_of(code), '')}"


def build_deck(size: int) -> list[str]:
    low = MIN_RANK_VALUE[normalize_deck(size)]
    return [f"{r}{s}" for r in RANKS if RANK_VALUE[r] >= low for s in SUITS]


def beats(defense: str, attack: str, trump: str) -> bool:
    if suit_of(defense) == suit_of(attack):
        return value(defense) > value(attack)
    return suit_of(defense) == trump and suit_of(attack) != trump


def payout(amount: int) -> int:
    """Выплата победителю: банк (по ставке с каждой стороны) минус комиссия."""
    return 2 * int(amount) * (100 - FEE_PERCENT) // 100


# ----- партия ---------------------------------------------------------------

class DurakMatch:
    """Партия на двух местах. seats: {0: uid | 'bot', 1: uid | 'bot'}."""

    def __init__(self, seats: dict, *, deck_size=36, transfer=False, cheat=False,
                 stake=None, rng: random.Random | None = None, now=None):
        self.id = uuid.uuid4().hex[:12]
        self.seats = {0: seats[0], 1: seats[1]}
        if self.seats[0] == self.seats[1]:
            raise DurakError("Нельзя играть с самим собой.")
        self.deck_size = normalize_deck(deck_size)
        self.transfer = bool(transfer)
        self.cheat = bool(cheat)
        self.stake = normalize_stake(stake)
        self.rng = rng or random.Random()
        self._now = now or time.time
        self.created_ts = self._now()
        self.touched_ts = self.created_ts
        # Ставка Stars: ждём оплату каждого живого игрока; бот «вносит» сам (казна).
        self.paid = {s: self.seats[s] == "bot" for s in (0, 1)}
        self.charges: set[str] = set()
        self.status = "await_pay" if self._stars_stake() else "ready"
        self.hands: dict[int, list[str]] = {0: [], 1: []}
        self.deck: list[str] = []
        self.trump_card: str | None = None
        self.trump: str | None = None
        self.table: list[dict] = []
        self.discard: list[str] = []
        self.attacker = 0
        self.phase = "attack"
        self.bout_cap = MAX_ATTACKS
        self.cheat_used = {0: False, 1: False}
        self.reveal: dict | None = None
        self.winner = None          # seat | "draw"
        self.durak: int | None = None
        self.settled = False
        self.chat: list[dict] = []
        self.log: list[str] = []
        self._emote_ts: dict[int, float | None] = {0: None, 1: None}

    # ----- состояние ставок и старт ------------------------------------------
    def _stars_stake(self) -> bool:
        return bool(self.stake and self.stake["currency"] == "stars")

    def seat_of(self, uid) -> int | None:
        for seat, owner in self.seats.items():
            if owner == uid:
                return seat
        return None

    def mark_paid(self, seat: int, charge_id: str = "") -> bool:
        if self.status != "await_pay" or seat not in self.paid or self.paid[seat]:
            return False
        if charge_id:
            if charge_id in self.charges:
                return False
            self.charges.add(charge_id)
        self.paid[seat] = True
        return True

    def all_paid(self) -> bool:
        return all(self.paid.values())

    def begin(self) -> None:
        if self.status == "await_pay":
            if not self.all_paid():
                raise DurakError("Ставки ещё не внесены.")
        elif self.status != "ready":
            raise DurakError("Партия уже идёт.")
        self._deal()
        self.status = "active"

    def cancel(self) -> list[int]:
        """Отмена до старта. Возвращает места, которые успели внести Stars (их надо вернуть)."""
        if self.status != "await_pay":
            raise DurakError("Партию уже нельзя отменить.")
        paid = [s for s in (0, 1) if self.seats[s] != "bot" and self.paid[s]]
        self.status = "cancelled"
        return paid

    def _deal(self) -> None:
        deck = build_deck(self.deck_size)
        self.rng.shuffle(deck)
        self.deck = deck
        self.trump_card = deck[-1]
        self.trump = suit_of(self.trump_card)
        for seat in (0, 1):
            self.hands[seat] = [self.deck.pop(0) for _ in range(HAND_SIZE)]
        trumps = [(value(c), s) for s in (0, 1) for c in self.hands[s] if suit_of(c) == self.trump]
        self.attacker = min(trumps)[1] if trumps else self.rng.choice((0, 1))
        self.bout_cap = min(MAX_ATTACKS, len(self.hands[1 - self.attacker]))
        self.phase = "attack"
        self._log(f"Козырь {SUIT_SYMBOL[self.trump]}. Первым ходит игрок {self.attacker + 1}.")

    # ----- правила -------------------------------------------------------------
    def _table_ranks(self) -> set[str]:
        ranks = {rank_of(p["att"]) for p in self.table}
        ranks |= {rank_of(p["def"]) for p in self.table if p["def"]}
        return ranks

    def _open(self) -> list[int]:
        return [i for i, p in enumerate(self.table) if p["def"] is None]

    def _table_cards(self) -> list[str]:
        cards = []
        for p in self.table:
            cards.append(p["att"])
            if p["def"]:
                cards.append(p["def"])
        return cards

    def _attack_ok(self, code: str) -> bool:
        if not self.table:
            return True
        return len(self.table) < self.bout_cap and rank_of(code) in self._table_ranks()

    def _transfer_ok(self, code: str) -> bool:
        if not self.transfer or not self.table or len(self.table) >= MAX_ATTACKS:
            return False
        if any(p["def"] for p in self.table):
            return False
        if any(rank_of(p["att"]) != rank_of(code) for p in self.table):
            return False
        # новый защищающийся (прежний атакующий) должен покрыть все карты, включая переведённую
        return len(self.hands[self.attacker]) >= len(self.table) + 1

    def _beat_index(self, code: str) -> int | None:
        for i in self._open():
            if beats(code, self.table[i]["att"], self.trump):
                return i
        return None

    def _pick(self, seat: int, raw) -> str:
        code = str(raw or "")
        if code not in self.hands[seat]:
            raise DurakError("Этой карты нет в руке.")
        return code

    def _cheat_allowed(self, seat: int) -> None:
        if not self.cheat:
            raise DurakError("Режим «Шулер» в этой партии выключен.")
        if self.cheat_used[seat]:
            raise DurakError("Подлог уже использован в этой партии.")

    def _open_reveal(self, cheater: int, code: str) -> None:
        self.reveal = {"by": 1 - cheater, "cheater": cheater, "card": code, "rolled": False}

    def _log(self, text: str) -> None:
        self.log.append(text)
        del self.log[:-LOG_KEEP]

    # ----- ходы ------------------------------------------------------------------
    def act(self, seat: int, action: dict) -> None:
        if self.status != "active" or self.winner is not None:
            raise DurakError("Партия сейчас не идёт.")
        if seat not in (0, 1):
            raise DurakError("Ты не игрок этой партии.")
        kind = str(action.get("type") or "")
        saved = self.reveal
        if self.reveal and seat == self.reveal["by"] and kind != "accuse":
            self.reveal = None      # окно поимки закрывает любой наш ход
        try:
            if kind == "accuse":
                self._accuse(seat)
            elif self.phase == "attack":
                if seat != self.attacker:
                    raise DurakError("Сейчас ходит соперник.")
                if kind == "attack":
                    self._attack(seat, action)
                elif kind == "pass":
                    self._pass(seat)
                else:
                    raise DurakError("Этот ход сейчас недоступен.")
            else:
                if seat == self.attacker:
                    raise DurakError("Сейчас ходит соперник.")
                if kind == "defend":
                    self._defend(seat, action)
                elif kind == "transfer":
                    self._transfer(seat, action)
                elif kind == "take":
                    self._take(seat)
                else:
                    raise DurakError("Этот ход сейчас недоступен.")
        except DurakError:
            self.reveal = saved
            raise
        self.touched_ts = self._now()
        self._auto_pass()
        self._check_end()

    def _attack(self, seat: int, a: dict) -> None:
        code = self._pick(seat, a.get("card"))
        fd = bool(a.get("fd"))
        if fd:
            if self._attack_ok(code):
                raise DurakError("Эта карта подходит и так — рубашкой её не кладут.")
            self._cheat_allowed(seat)
            self.cheat_used[seat] = True
        elif len(self.table) >= self.bout_cap:
            raise DurakError(f"Больше карт подкинуть нельзя: лимит {self.bout_cap}.")
        elif not self._attack_ok(code):
            raise DurakError("Подкинуть можно только карту того же ранга, что уже на столе.")
        self.hands[seat].remove(code)
        self.table.append({"att": code, "att_by": seat, "att_fd": fd,
                           "def": None, "def_by": None, "def_fd": False})
        self.phase = "defend"
        if fd:
            self._open_reveal(seat, code)
            self._log(f"Игрок {seat + 1} подложил карту рубашкой.")
        else:
            self._log(f"Игрок {seat + 1} атакует {show(code)}.")

    def _defend(self, seat: int, a: dict) -> None:
        code = self._pick(seat, a.get("card"))
        fd = bool(a.get("fd"))
        idx = self._beat_index(code)
        if fd:
            if idx is not None:
                raise DurakError("Эту карту можно побить честно — рубашкой её не кладут.")
            open_ = self._open()
            if not open_:
                raise DurakError("Сейчас нечего бить.")
            self._cheat_allowed(seat)
            self.cheat_used[seat] = True
            idx = open_[0]
        elif idx is None:
            raise DurakError("Этой картой не побить.")
        self.hands[seat].remove(code)
        pair = self.table[idx]
        pair["def"], pair["def_by"], pair["def_fd"] = code, seat, fd
        if fd:
            self._open_reveal(seat, code)
            self._log(f"Игрок {seat + 1} отбился рубашкой.")
        else:
            self._log(f"Игрок {seat + 1} бьёт {show(code)}.")
        if not self._open():
            self.phase = "attack"

    def _transfer(self, seat: int, a: dict) -> None:
        if not self.transfer:
            raise DurakError("Режим «Переводной» в этой партии выключен.")
        code = self._pick(seat, a.get("card"))
        fd = bool(a.get("fd"))
        ok = self._transfer_ok(code)
        if fd:
            if ok:
                raise DurakError("Эту карту можно перевести честно — рубашкой не нужно.")
            self._cheat_allowed(seat)
            self.cheat_used[seat] = True
        elif not ok:
            raise DurakError("Перевести можно картой того же ранга, пока ничего не побито.")
        self.hands[seat].remove(code)
        self.table.append({"att": code, "att_by": seat, "att_fd": fd,
                           "def": None, "def_by": None, "def_fd": False})
        if fd:
            self._open_reveal(seat, code)
        # переводящий становится атакующим; прежний атакующий защищается
        self.attacker = seat
        self.bout_cap = min(MAX_ATTACKS, len(self.hands[1 - seat]))
        self.phase = "defend"
        self._log(f"Игрок {seat + 1} перевёл атаку картой {show(code)}.")

    def _take(self, seat: int) -> None:
        if not self._open():
            raise DurakError("Нечего брать.")
        self._log(f"Игрок {seat + 1} берёт карты.")
        self._end_bout(next_attacker=1 - seat, to_hand=seat)

    def _pass(self, seat: int) -> None:
        if not self.table or self._open():
            raise DurakError("«Бито» — когда все карты на столе побиты.")
        self._log("Бито.")
        self._end_bout(next_attacker=1 - seat)

    def _accuse(self, seat: int) -> None:
        r = self.reveal
        if not r or seat != r["by"]:
            raise DurakError("Ловить сейчас некого.")
        self._log(f"Шулер пойман: рубашкой была {show(r['card'])}. Весь стол — ему.")
        self._end_bout(next_attacker=seat, to_hand=r["cheater"])

    def _end_bout(self, next_attacker: int, to_hand: int | None = None) -> None:
        cards = self._table_cards()
        if to_hand is None:
            self.discard.extend(cards)
        else:
            self.hands[to_hand].extend(cards)
        self.table = []
        self.reveal = None
        self.attacker = next_attacker
        self._draw()
        self.bout_cap = min(MAX_ATTACKS, len(self.hands[1 - self.attacker]))
        self.phase = "attack"

    def _draw(self) -> None:
        for seat in (self.attacker, 1 - self.attacker):
            while len(self.hands[seat]) < HAND_SIZE and self.deck:
                self.hands[seat].append(self.deck.pop(0))

    def _auto_pass(self) -> None:
        """Ход заканчивается сам, если защищаться некем или атаковать нечем.

        В режиме «Шулер» атакующий, у которого ещё есть подлог, сам решает: пас или рубашка.
        Окно поимки открыто — ничего не решаем, ждём ответа ловящего.
        """
        while self.phase == "attack" and self.table and self.winner is None and not self.reveal:
            if not self.hands[1 - self.attacker]:
                self._pass(self.attacker)
                continue
            if any(self._attack_ok(c) for c in self.hands[self.attacker]):
                return
            if self.cheat and not self.cheat_used[self.attacker] and self.hands[self.attacker]:
                return
            self._pass(self.attacker)

    def _check_end(self) -> None:
        if self.deck or self.table or self.winner is not None:
            return
        empty = [s for s in (0, 1) if not self.hands[s]]
        if len(empty) == 2:
            self.winner, self.durak = "draw", None
            self._log("Ничья: у обоих закончились карты.")
        elif len(empty) == 1:
            self.winner, self.durak = empty[0], 1 - empty[0]
            self._log(f"Игра окончена. Дурак — игрок {self.durak + 1}.")
        if self.winner is not None:
            self.status = "finished"

    def outcome(self, seat: int) -> str | None:
        if self.winner is None:
            return None
        if self.winner == "draw":
            return "refund"
        return "win" if self.winner == seat else "lose"

    # ----- реакции ---------------------------------------------------------------
    def emote(self, seat: int, key, now: float | None = None) -> None:
        if seat not in (0, 1):
            raise DurakError("Ты не игрок этой партии.")
        key = str(key or "")
        if key not in EMOTES:
            raise DurakError("Такой реакции нет.")
        t = self._now() if now is None else now
        last = self._emote_ts.get(seat)
        if last is not None and t - last < EMOTE_COOLDOWN:
            raise DurakError("Не так часто — подожди пару секунд.")
        self._emote_ts[seat] = t
        self.chat.append({"seat": seat, "key": key, "text": EMOTES[key], "ts": t})
        del self.chat[:-CHAT_KEEP]

    # ----- бот -------------------------------------------------------------------
    def _actor(self) -> int | None:
        if self.status != "active" or self.winner is not None:
            return None
        return self.attacker if self.phase == "attack" else 1 - self.attacker

    def bot_choice(self, seat: int) -> dict:
        rng, hand = self.rng, self.hands[seat]
        weak = lambda c: (suit_of(c) == self.trump, value(c))  # noqa: E731
        if self.phase == "attack":
            ok = [c for c in hand if self._attack_ok(c)]
            if not self.table:
                return {"type": "attack", "card": min(hand, key=weak)}
            if ok:
                return {"type": "attack", "card": min(ok, key=weak)}
            bad = [c for c in hand if not self._attack_ok(c)]
            if self.cheat and not self.cheat_used[seat] and bad and rng.random() < BOT_CHEAT_CHANCE:
                return {"type": "attack", "card": min(bad, key=weak), "fd": True}
            return {"type": "pass"}
        transfers = [c for c in hand if self._transfer_ok(c)]
        if transfers and rng.random() < BOT_TRANSFER_CHANCE:
            return {"type": "transfer", "card": min(transfers, key=weak)}
        beaters = [c for c in hand if self._beat_index(c) is not None]
        if beaters:
            return {"type": "defend", "card": min(beaters, key=weak)}
        bad = [c for c in hand if self._beat_index(c) is None]
        if self.cheat and not self.cheat_used[seat] and bad and rng.random() < BOT_CHEAT_CHANCE:
            return {"type": "defend", "card": min(bad, key=weak), "fd": True}
        return {"type": "take"}

    def run_bots(self) -> None:
        """Делает ходы ботов, пока ход не у человека или партия не закончена."""
        for _ in range(400):
            if self.status != "active" or self.winner is not None:
                return
            r = self.reveal
            if r and not r["rolled"] and self.seats[r["by"]] == "bot":
                r["rolled"] = True
                if self.rng.random() < BOT_CATCH_CHANCE:
                    self.act(r["by"], {"type": "accuse"})
                    continue
            actor = self._actor()
            if actor is None or self.seats[actor] != "bot":
                return
            self.act(actor, self.bot_choice(actor))

    # ----- представление для игрока -----------------------------------------------
    def _face(self, code, by, fd, seat):
        if fd and by != seat:
            return {"card": None, "hidden": True}
        return {"card": code, "hidden": False}

    def view(self, seat: int | None = None) -> dict:
        seat = seat if seat in (0, 1) else None
        mine = list(self.hands.get(seat, [])) if seat is not None else []
        opp = None if seat is None else 1 - seat
        actor = self._actor()
        my_turn = seat is not None and actor == seat
        table = []
        for p in self.table:
            att = self._face(p["att"], p["att_by"], p["att_fd"], seat)
            dfn = self._face(p["def"], p["def_by"], p["def_fd"], seat) if p["def"] else None
            table.append({"att": att, "def": dfn})
        playable, transferable = [], []
        if my_turn and self.phase == "attack":
            playable = [c for c in mine if self._attack_ok(c)]
        elif my_turn and self.phase == "defend":
            playable = [c for c in mine if self._beat_index(c) is not None]
            transferable = [c for c in mine if self._transfer_ok(c)]
        can_accuse = bool(self.reveal and seat is not None and self.reveal["by"] == seat)
        return {
            "id": self.id,
            "status": self.status,
            "phase": self.phase,
            "deck_size": self.deck_size,
            "transfer": self.transfer,
            "cheat": self.cheat,
            "stake": self.stake,
            "paid": {str(s): bool(v) for s, v in self.paid.items()},
            "my_seat": seat,
            "attacker": self.attacker,
            "defender": 1 - self.attacker,
            "turn": actor,
            "my_turn": my_turn,
            "trump": self.trump,
            "trump_card": self.trump_card if self.deck else None,
            "deck_left": len(self.deck),
            "hand": sorted(mine, key=lambda c: (SUITS.index(suit_of(c)), value(c))),
            "opp_count": len(self.hands[opp]) if opp is not None else 0,
            "table": table,
            "discard_count": len(self.discard),
            "bout_limit": self.bout_cap,
            "playable": playable,
            "transferable": transferable,
            "can_pass": my_turn and self.phase == "attack" and bool(self.table) and not self._open(),
            "can_take": my_turn and self.phase == "defend" and bool(self._open()),
            "can_accuse": can_accuse,
            "cheat_ok": bool(my_turn and self.cheat and seat is not None and not self.cheat_used[seat]),
            "cheat_used": {str(s): bool(v) for s, v in self.cheat_used.items()},
            "reveal_pending": bool(self.reveal),
            "winner": self.winner,
            "durak": self.durak,
            "chat": [dict(x) for x in self.chat[-20:]],
            "log": self.log[-12:],
        }


# ----- хранилище партий (живёт в памяти процесса, как комнаты и нарды) --------

MATCHES: dict[str, DurakMatch] = {}
ACTIVE: dict[tuple, str] = {}        # ключ ("solo", uid) или ("room", код) -> id партии
PLAYER_KEY: dict[int, tuple] = {}    # uid -> ключ, по которому искать текущую партию


def current_match(uid: int) -> DurakMatch | None:
    key = PLAYER_KEY.get(uid)
    mid = ACTIVE.get(key) if key else None
    return MATCHES.get(mid) if mid else None


def register_match(key: tuple, match: DurakMatch, players) -> None:
    MATCHES[match.id] = match
    ACTIVE[key] = match.id
    for uid in players:
        if uid != "bot":
            PLAYER_KEY[int(uid)] = key


def forget_stale(now: float | None = None) -> None:
    t = time.time() if now is None else now
    for mid, m in list(MATCHES.items()):
        if m.status in ("finished", "cancelled") and t - m.touched_ts > MATCH_KEEP_SECONDS:
            del MATCHES[mid]
    for key, mid in list(ACTIVE.items()):
        if mid not in MATCHES:
            del ACTIVE[key]


def try_begin(match: DurakMatch) -> bool:
    """Стартует партию со Stars-ставкой, когда внесли все. Деньги здесь не трогаем.

    Если первым ходит бот, он сразу делает свои ходы, иначе партия бы зависла.
    """
    if match.status == "await_pay" and match.all_paid():
        match.begin()
        match.run_bots()
        return True
    return False


def stars_payload(match: DurakMatch, uid: int) -> str:
    return f"durak:{match.id}:{int(uid)}:{uuid.uuid4().hex[:8]}"


def parse_payload(payload: str):
    parts = str(payload or "").split(":")
    if len(parts) != 4 or parts[0] != "durak" or not parts[2].isdigit():
        return None
    return parts[1], int(parts[2])


def precheckout_ok(payload: str, from_uid: int, currency: str, total: int) -> bool:
    parsed = parse_payload(payload)
    if not parsed or parsed[1] != int(from_uid) or currency != "XTR":
        return False
    match = MATCHES.get(parsed[0])
    if not match or match.status != "await_pay" or not match.stake:
        return False
    seat = match.seat_of(int(from_uid))
    return seat is not None and not match.paid[seat] and int(total) == match.stake["amount"]


def on_stars_paid(payload: str, charge_id: str, total: int) -> dict:
    """Разбирает успешный платёж Stars по ставке дурака.

    result:
      paid      — ставка засчитана, партия стартует, если внесли все;
      duplicate — этот charge уже учтён (ничего не начисляем);
      orphan    — партии уже нет (отменена или не нашлась): Stars уходят на звёздный кредит;
      invalid   — payload не наш или сумма не совпала (не начисляем, нужна проверка вручную).
    """
    parsed = parse_payload(payload)
    if not parsed:
        return {"result": "invalid", "match": None, "seat": None}
    match = MATCHES.get(parsed[0])
    if match and str(charge_id) in match.charges:
        return {"result": "duplicate", "match": match, "seat": match.seat_of(parsed[1])}
    if not match or match.status != "await_pay":
        return {"result": "orphan", "match": None, "seat": None, "amount": int(total)}
    seat = match.seat_of(parsed[1])
    if seat is None or int(total) != (match.stake or {}).get("amount"):
        return {"result": "invalid", "match": None, "seat": None}
    if not match.mark_paid(seat, str(charge_id)):
        # место уже оплачено другим способом: деньги не теряем, уходят на звёздный кредит
        return {"result": "orphan", "match": None, "seat": None, "amount": int(total)}
    try_begin(match)
    return {"result": "paid", "match": match, "seat": seat}


__all__ = [
    "DECK_SIZES", "EMOTES", "DurakError", "DurakMatch", "normalize_deck", "normalize_stake",
    "build_deck", "beats", "payout", "show", "current_match", "register_match", "forget_stale",
    "stars_payload", "parse_payload", "precheckout_ok", "on_stars_paid",
]
