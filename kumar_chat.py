"""Group assistant. Chat ranks never confer global game administrator access.

Only observed Telegram members can be resolved; no API enumerates group members.
All chat-specific state lives in _global.chat_assistant, outside economy records.
"""

import asyncio
import hashlib
import html
import logging
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from aiogram import BaseMiddleware, F
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandObject
from aiogram.types import ChatPermissions, InlineKeyboardMarkup, InlineKeyboardButton
from kumar_tx import transfer as tx_transfer, TxError as TxError

RANKS = ("Житель", "Смотрящий", "Бригадир", "Авторитет", "Правая рука", "Хозяин района")
PERMS = {
    "варн": 1,
    "снять варн": 1,
    "варны очистить": 3,
    "мут": 2,
    "размут": 2,
    "кик": 2,
    "бан": 3,
    "разбан": 3,
    "общий сбор": 2,
    "кик молчунов": 3,
    "настройки чата": 3,
    "правила": 3,
    "приветствие": 3,
    "антиспам": 3,
    "журнал": 3,
    "права команды": 4,
    "ранги": 4,
}
ACTIONS = {
    "обнять": "обнимает",
    "поцеловать": "целует",
    "пнуть": "легонько пинает",
    "дать пять": "даёт пять",
    "пожать руку": "жмёт руку",
    "похвалить": "хвалит: вот это красавчик!",
    "оскорбить": "подкалывает: ну ты и кебаб без соуса!",
    "подкатить к": "подкатывает",
    "кинуть тапком": "кидает мягким тапком в",
    "угостить кебабом": "угощает кебабом",
}
HELP = {
    "Профили": [
        ("кто я", "анкета"),
        ("кто ты @ник", "чужая анкета"),
        ("мой профиль", "подробные игровые данные"),
        ("мой айди", "Telegram ID"),
        ("досье @ник", "игровая история"),
        ("стата @ник", "активность участника"),
        ("день рождения @ник", "посмотреть дату"),
        ("день рождения 15.06", "указать свою дату"),
    ],
    "Отношения": [
        ("брак @ник", "предложить брак"),
        ("брак да", "принять"),
        ("развод", "расторгнуть"),
        ("браки", "пары беседы"),
        ("отношения @ник", "предложить отношения"),
        ("отношения да", "принять отношения"),
        ("расстаться", "закончить отношения"),
        ("шипперим", "случайная пара"),
        ("совместимость @ник", "шуточный процент"),
    ]
    + [(k + " @ник", v) for k, v in ACTIONS.items()],
    "Модерация": [
        ("мут 30м @ник", "мут; без времени — 30 минут"),
        ("размут @ник", "разрешить сообщения"),
        ("бан 1д @ник", "бан; без времени — бессрочно"),
        ("разбан @ник", "снять бан"),
        ("кик @ник", "исключить с возможностью вернуться"),
        ("варн @ник причина", "предупреждение"),
        ("варны @ник", "история предупреждений"),
        ("снять варн @ник", "снять последнее"),
        ("варны очистить @ник", "снять все"),
        ("банлист", "известные боту баны"),
        ("мутлист", "известные боту муты"),
    ],
    "Статистика": [
        ("топ чата", "актив за всё время наблюдения"),
        ("кто актив", "топ активности"),
        ("кто молчит", "неактивные за настроенный срок"),
        ("актив чата", "общие счётчики"),
        ("стата дня", "за сутки UTC"),
        ("стата недели", "за 7 дней"),
        ("стата месяца", "за 30 дней"),
        ("новички", "вступившие за неделю"),
        ("достижения", "личные достижения"),
    ],
    "Экономика": [
        ("кошелёк", "общий игровой баланс"),
        ("дай @ник 100", "перевод"),
        ("топ богатых", "богатые участники беседы"),
        ("богачи чата", "рейтинг богатства"),
        ("топ авторитетов", "рейтинг авторитета"),
        ("долг @ник 500", "предложить запись: участник должен тебе"),
        ("долг да", "подтвердить долг"),
        ("долги", "свои долги и расписки"),
        ("погасить долг", "вернуть первый долг; можно указать ID"),
        ("работа", "взять работу раз в сутки"),
        ("зарплата", "забрать 200 через 20 минут"),
        ("вызвать на дуэль @ник", "игровая дуэль, ставка 100"),
    ],
    "Развлечения": [
        ("кумар", "обратиться к Кумару"),
        ("пинг", "проверка связи"),
        ("данет вопрос", "да или нет"),
        ("кто сегодня легенда", "случайный участник дня"),
        ("кто лох", "дружеский случайный выбор"),
        ("рулетка", "шуточный исход без ставки"),
        ("предсказание", "совет дня"),
        ("шанс вопрос", "шуточная вероятность"),
        ("монетка", "орёл или решка"),
        ("скажи текст", "повторить до 500 символов"),
    ],
    "Администрация": [
        ("+смотрящий @ник", "варны"),
        ("+бригадир @ник", "муты и кики"),
        ("+авторитет @ник", "баны и настройки"),
        ("+правая рука @ник", "управление младшими рангами"),
        ("-ранг @ник", "снять ранг"),
        ("ранг @ник", "посмотреть полномочия"),
        ("хозяин района", "восстановить хозяина: только создатель Telegram-группы"),
        ("журнал", "последние действия"),
        ("права команды мут 3", "минимальный ранг 0–5; настройки прав не ниже ранга 4"),
    ],
    "Настройки чата": [
        ("настройки чата", "показать настройки"),
        ("правила текст", "задать правила; без текста — прочитать"),
        ("приветствие текст", "задать приветствие, {имя} — участник"),
        ("антиспам вкл", "вкл / выкл"),
        ("молчуны 30", "срок неактивности 7–365 дней"),
        ("общий сбор текст", "позвать известных участников"),
        ("кик молчунов", "предпросмотр списка"),
        ("кик молчунов подтвердить", "подтвердить за 60 секунд"),
        ("события вкл", "вкл / выкл случайные события"),
    ],
}
ALIASES = {"богачи чата": "топ богатых", "кто актив": "топ чата"}
EXACT = {
    "кто я",
    "мой профиль",
    "мой айди",
    "топ чата",
    "кто актив",
    "топ богатых",
    "богачи чата",
    "топ авторитетов",
    "актив чата",
    "новички",
    "брак да",
    "отношения да",
    "долг да",
    "развод",
    "расстаться",
    "браки",
    "шипперим",
    "пинг",
    "кто сегодня легенда",
    "кто лох",
    "рулетка",
    "предсказание",
    "монетка",
    "банлист",
    "мутлист",
    "кто молчит",
    "стата дня",
    "стата недели",
    "стата месяца",
    "кошелёк",
    "долги",
    "работа",
    "зарплата",
    "помощь",
    "настройки чата",
    "журнал",
    "хозяин района",
    "достижения",
}
PREFIXES = sorted(
    set(ACTIONS)
    | {
        "кто ты",
        "досье",
        "стата",
        "брак",
        "отношения",
        "совместимость",
        "данет",
        "шанс",
        "скажи",
        "мут",
        "размут",
        "бан",
        "разбан",
        "кик",
        "варн",
        "варны",
        "снять варн",
        "варны очистить",
        "+смотрящий",
        "+бригадир",
        "+авторитет",
        "+правая рука",
        "-ранг",
        "ранг",
        "общий сбор",
        "кик молчунов",
        "день рождения",
        "дай",
        "долг",
        "погасить долг",
        "вызвать на дуэль",
        "помощь",
        "правила",
        "приветствие",
        "антиспам",
        "молчуны",
        "события",
        "права команды",
    },
    key=len,
    reverse=True,
)


def parse(value):
    value = " ".join((value or "").strip().split())
    low = value.casefold()
    if low in EXACT:
        return ALIASES.get(low, low), ""
    for prefix in PREFIXES:
        if low == prefix or low.startswith(prefix + " "):
            return prefix, value[len(prefix) :].strip()
    return None, ""


class ChatError(ValueError):
    pass


class ChatAssistant:
    def __init__(self, B, cid):
        self.B, self.cid = B, str(cid)

    @property
    def now(self):
        return self.B.now_local().timestamp()

    @property
    def data(self):
        d = (
            self.B.get_global_data()
            .setdefault("chat_assistant", {})
            .setdefault(self.cid, {})
        )
        for k in (
            "members",
            "ranks",
            "permissions",
            "days",
            "proposals",
            "pairs",
            "warnings",
            "sanctions",
            "jobs",
            "cooldowns",
        ):
            d.setdefault(k, {})
        d.setdefault("debts", [])
        d.setdefault("audit", [])
        d.setdefault(
            "settings",
            {
                "antispam": True,
                "silent_days": 30,
                "welcome": "Добро пожаловать, {имя}!",
                "rules": "Уважай участников и не флуди.",
                "events": False,
            },
        )
        return d

    def see(self, user, joined=False):
        if not user or user.is_bot:
            return None
        m = self.data["members"].setdefault(
            str(user.id),
            {
                "first": self.now,
                "last": self.now,
                "messages": 0,
                "joined": None,
                "present": True,
            },
        )
        m.update(name=user.full_name, username=user.username or "", present=True)
        if joined:
            m["joined"] = self.now
        self.B.get_user_economy(user.id, user.full_name)
        return m

    def name(self, uid):
        return self.data["members"].get(str(uid), {}).get("name", str(uid))

    def rank(self, uid):
        return int(self.data["ranks"].get(str(uid), 0))

    def log(self, actor, action, target="", detail=""):
        self.data["audit"].append(
            {
                "ts": self.now,
                "actor": str(actor),
                "action": action,
                "target": str(target),
                "detail": detail[:500],
            }
        )
        del self.data["audit"][:-1000]

    def require(self, uid, command, target=None):
        level = self.data["permissions"].get(command, PERMS.get(command, 0))
        if self.rank(uid) < level:
            raise ChatError(f"Нужен ранг: {RANKS[level]}.")
        if target is not None and (
            str(uid) == str(target) or self.rank(uid) <= self.rank(target)
        ):
            raise ChatError(
                "Нельзя действовать на себя или участника с равным/старшим рангом."
            )

    def resolve(self, message, args):
        match = re.search(r"(?<!\w)@([\w]{3,32})", args)
        if match:
            found = [
                int(k)
                for k, v in self.data["members"].items()
                if v.get("username", "").casefold() == match[1].casefold()
            ]
            if len(found) != 1:
                raise ChatError(
                    "Не знаю этот @ник. Пусть участник напишет в чат, или используй реплай."
                )
            return found[0], (args[: match.start()] + args[match.end() :]).strip()
        reply = message.reply_to_message
        if reply and reply.from_user and not reply.from_user.is_bot:
            if str(reply.from_user.id) not in self.data["members"]:
                self.see(reply.from_user)
            return reply.from_user.id, args
        raise ChatError("Укажи @username или ответь командой на сообщение участника.")

    def econ(self, uid):
        return self.B.get_user_economy(int(uid))

    def active(self):
        return [k for k, v in self.data["members"].items() if v.get("present")]

    def count(self, message):
        m = self.see(message.from_user)
        if m is None:
            return
        d = self.data
        ids = d.setdefault("seen_ids", [])
        if message.message_id in ids:
            return
        ids.append(message.message_id)
        del ids[:-200]
        m["messages"] += 1
        m["last"] = self.now
        day = datetime.fromtimestamp(self.now, timezone.utc).date().isoformat()
        bucket = d["days"].setdefault(day, {})
        key = str(message.from_user.id)
        bucket[key] = bucket.get(key, 0) + 1
        cutoff = (
            (datetime.fromtimestamp(self.now, timezone.utc) - timedelta(days=35))
            .date()
            .isoformat()
        )
        d["days"] = {k: v for k, v in d["days"].items() if k >= cutoff}

    def stats(self, uid, days=None):
        if days is None:
            return self.data["members"][str(uid)]["messages"]
        cutoff = (
            datetime.fromtimestamp(self.now, timezone.utc).date()
            - timedelta(days=days - 1)
        ).isoformat()
        return sum(
            v.get(str(uid), 0) for k, v in self.data["days"].items() if k >= cutoff
        )

    def profile(self, uid, detail=False):
        e = self.econ(uid)
        m = self.data["members"][str(uid)]
        out = f"👤 {e.get('nickname') or self.name(uid)}\nID: {uid}\n{self.B.get_title(e['authority'])} · {RANKS[self.rank(uid)]}\n🚬 {e['balance']} · 🔥 {e['authority']}\nСообщений: {m['messages']} · за 7 дней: {self.stats(uid,7)}"
        if detail:
            clan = self.B.get_clan(e.get("clan_id")) or {}
            out += "\n" + e.get("social_bio", "")[:300]
            out += f"\nЗамутов: {e.get('zamuts_done',0)} · побед в дуэлях: {e.get('duels_won',0)}\nКебабов: {e.get('kebabs',0)} · бригада: {clan.get('name','нет')}\nИмущество: {', '.join(e.get('items',[])) or 'нет'}\nБизнес: {'есть' if self.B.has_kebab_shop(e) else 'нет'}"
        return out

    def transfer(self, uid, target, amount):
        if uid == target or not 1 <= amount <= 100000000:
            raise ChatError("Выбери другого участника и сумму 1–100000000.")
        a, b = self.econ(uid), self.econ(target)
        try:
            tx_transfer(a, b, amount, reason="Перевод в чате", now=self.now)
        except TxError as exc:
            raise ChatError(str(exc)) from exc

    def cooldown(self, uid, key, seconds):
        k = f"{uid}:{key}"
        last = self.data["cooldowns"].get(k, -1e12)
        if self.now - last < seconds:
            raise ChatError("Слишком часто. Попробуй позже.")
        self.data["cooldowns"][k] = self.now

    async def protected(self, message, target):
        self.require(message.from_user.id, "_target", target)
        member = await message.bot.get_chat_member(int(self.cid), target)
        if member.status in ("creator", "administrator") or member.user.is_bot:
            raise ChatError("Администраторы Telegram и боты защищены.")

    async def moderate(self, message, command, target, args):
        uid = message.from_user.id
        self.require(uid, command, target)
        await self.protected(message, target)
        self.require(uid, command, target)
        if command == "варн":
            if not args:
                raise ChatError("Укажи причину предупреждения.")
            self.warn(uid, target, args)
            return "⚠️ Предупреждение записано."
        if command in ("снять варн", "варны очистить"):
            active = [
                w
                for w in self.data["warnings"].get(str(target), [])
                if not w.get("removed")
            ]
            if not active:
                raise ChatError("Активных предупреждений нет.")
            for w in active if command == "варны очистить" else active[-1:]:
                w["removed"] = self.now
            self.log(uid, command, target)
            return "Предупреждения обновлены, история сохранена."
        duration = 0
        if args:
            match = re.fullmatch(r"(\d{1,4})([мчд])", args.casefold())
            if not match:
                raise ChatError("Время: 30м, 2ч или 1д.")
            duration = int(match[1]) * {"м": 60, "ч": 3600, "д": 86400}[match[2]]
            if not 60 <= duration <= 366 * 86400:
                raise ChatError("Срок от минуты до 366 дней.")
        until = (
            int(self.now + (duration or 1800))
            if command == "мут"
            else int(self.now + duration) if duration else 0
        )
        bot = message.bot
        cid = int(self.cid)
        if command == "мут":
            await bot.restrict_chat_member(
                cid,
                target,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until,
            )
        elif command == "размут":
            chat = await bot.get_chat(cid)
            permissions = chat.permissions
            if permissions is None:
                raise ChatError("Не удалось получить обычные права чата.")
            await bot.restrict_chat_member(cid, target, permissions=permissions)
        elif command == "бан":
            await bot.ban_chat_member(cid, target, until_date=until)
        elif command == "разбан":
            await bot.unban_chat_member(cid, target, only_if_banned=True)
        elif command == "кик":
            await bot.ban_chat_member(cid, target)
            self.data["sanctions"][f"бан:{target}"] = {
                "target": target,
                "type": "бан",
                "until": 0,
            }
            self.data["members"][str(target)]["present"] = False
            self.log(uid, "кик: исключён, ожидает разблокировки", target)
            await bot.unban_chat_member(cid, target, only_if_banned=True)
            self.data["sanctions"].pop(f"бан:{target}", None)
        if command == "бан":
            self.data["members"][str(target)]["present"] = False
        if command in ("мут", "бан"):
            self.data["sanctions"][f"{command}:{target}"] = {
                "target": target,
                "type": command,
                "until": until,
            }
        if command in ("размут", "разбан"):
            self.data["sanctions"].pop(
                f"{'мут' if command=='размут' else 'бан'}:{target}", None
            )
        self.log(uid, command, target, args)
        return f"Готово: {command} — {self.name(target)}."

    def warn(self, uid, target, reason):
        warnings = self.data["warnings"].setdefault(str(target), [])
        warnings.append(
            {
                "id": uuid.uuid4().hex[:8],
                "ts": self.now,
                "actor": uid,
                "reason": reason[:300],
                "removed": 0,
            }
        )
        del warnings[:-1000]
        self.log(uid, "варн", target, reason)

    def silent(self):
        since = self.now - self.data["settings"]["silent_days"] * 86400
        return [
            k
            for k in self.active()
            if self.rank(k) == 0
            and self.data["members"][k]["last"] < since
            and self.data["members"][k]["first"] < since
        ]

    async def execute(self, message, cmd, args):
        uid = message.from_user.id
        d = self.data
        settings = d["settings"]
        if cmd != "хозяин района" and not (cmd == "правила" and not args):
            self.require(uid, cmd)
        if cmd == "хозяин района":
            member = await message.bot.get_chat_member(int(self.cid), uid)
            if member.status != "creator":
                raise ChatError(
                    "Восстановить хозяина может только создатель Telegram-группы."
                )
            d["ranks"] = {k: v for k, v in d["ranks"].items() if v != 5}
            d["ranks"][str(uid)] = 5
            self.log(uid, cmd, uid)
            return "Ты — Хозяин района этой беседы."
        if cmd == "помощь":
            return self.help(args)
        if cmd in ("кто я", "мой профиль", "мой айди", "кошелёк", "достижения"):
            if cmd == "мой айди":
                return f"Telegram ID: {uid}"
            if cmd == "кошелёк":
                return (
                    f"🚬 {self.econ(uid)['balance']} напасов (общая экономика Кумара)."
                )
            if cmd == "достижения":
                e = self.econ(uid)
                m = d["members"][str(uid)]
                earned = [
                    label
                    for ok, label in [
                        (m["messages"] >= 1, "Первый голос"),
                        (m["messages"] >= 100, "Завсегдатай"),
                        (m["messages"] >= 1000, "Душа беседы"),
                        (e.get("zamuts_done", 0) >= 10, "Бывалый на замутах"),
                        (self.B.has_kebab_shop(e), "Предприниматель"),
                        (str(uid) in d["pairs"], "Нашёл пару"),
                    ]
                    if ok
                ]
                return "🏅 " + ", ".join(earned)
            return self.profile(uid, cmd == "мой профиль")
        if cmd in (
            "топ чата",
            "топ богатых",
            "топ авторитетов",
            "стата дня",
            "стата недели",
            "стата месяца",
            "актив чата",
            "кто молчит",
            "новички",
        ):
            members = self.active()
            days = {"стата дня": 1, "стата недели": 7, "стата месяца": 30}.get(cmd)
            if cmd == "актив чата":
                return f"Участников замечено: {len(members)}\nСообщений всего: {sum(self.stats(k) for k in d['members'])}\nСегодня UTC: {sum(self.stats(k,1) for k in d['members'])}\nЗа 7 / 30 дней: {sum(self.stats(k,7) for k in d['members'])} / {sum(self.stats(k,30) for k in d['members'])}"
            if cmd == "кто молчит":
                return "Молчуны:\n" + "\n".join(
                    self.name(k) for k in self.silent()[:30]
                )
            if cmd == "новички":
                return "Вступили за неделю:\n" + "\n".join(
                    self.name(k)
                    for k in members
                    if d["members"][k].get("joined")
                    and self.now - d["members"][k]["joined"] < 604800
                )
            score = lambda k: (
                self.econ(k)["balance" if cmd == "топ богатых" else "authority"]
                if cmd in ("топ богатых", "топ авторитетов")
                else self.stats(k, days)
            )
            return (
                cmd
                + " (известные боту участники):\n"
                + "\n".join(
                    f"{i}. {self.name(k)} — {score(k)}"
                    for i, k in enumerate(
                        sorted(members, key=score, reverse=True)[:15], 1
                    )
                )
            )
        if cmd == "ранг":
            target, _ = (
                self.resolve(message, args)
                if args or message.reply_to_message
                else (uid, "")
            )
            return f"{self.name(target)}: {RANKS[self.rank(target)]}"
        if cmd.startswith("+") or cmd == "-ранг":
            target, _ = self.resolve(message, args)
            self.require(uid, "ранги", target)
            level = {
                "+смотрящий": 1,
                "+бригадир": 2,
                "+авторитет": 3,
                "+правая рука": 4,
                "-ранг": 0,
            }[cmd]
            if level >= self.rank(uid):
                raise ChatError("Можно назначать только ранг ниже своего.")
            d["ranks"][str(target)] = level
            self.log(uid, cmd, target)
            return f"{self.name(target)}: {RANKS[level]} (только эта беседа)."
        if cmd == "права команды":
            self.require(uid, cmd)
            match = re.fullmatch(r"(.+) ([0-5])", args.casefold())
            if not match:
                raise ChatError("Пример: права команды мут 3")
            command, level = ALIASES.get(match[1], match[1]), int(match[2])
            if command not in set(PERMS) | EXACT | set(PREFIXES):
                raise ChatError("Для этой команды нельзя менять права.")
            if command in ("ранги", "права команды"):
                level = max(4, level)
            if level >= self.rank(uid) and self.rank(uid) < 5:
                raise ChatError("Нельзя управлять полномочиями своего уровня.")
            d["permissions"][command] = level
            self.log(uid, cmd, command, str(level))
            return "Права команды сохранены для этой беседы."
        if cmd in (
            "мут",
            "размут",
            "бан",
            "разбан",
            "кик",
            "варн",
            "снять варн",
            "варны очистить",
        ):
            target, rest = self.resolve(message, args)
            return await self.moderate(message, cmd, target, rest)
        if cmd == "варны":
            target, _ = self.resolve(message, args)
            return "Предупреждения (последние 20):\n" + "\n".join(
                f"{w['id']} · {datetime.fromtimestamp(w['ts'],timezone.utc):%d.%m %H:%M} UTC · {'снято' if w['removed'] else 'активно'} · {w['reason']}"
                for w in d["warnings"].get(str(target), [])[-20:]
            )
        if cmd in ("банлист", "мутлист"):
            kind = "бан" if cmd == "банлист" else "мут"
            return (
                cmd
                + ":\n"
                + "\n".join(
                    self.name(v["target"])
                    for v in d["sanctions"].values()
                    if v["type"] == kind and (not v["until"] or v["until"] > self.now)
                )
            )
        if cmd in ("кто ты", "досье", "стата", "день рождения"):
            if cmd == "день рождения" and re.fullmatch(r"\d{2}\.\d{2}", args):
                try:
                    datetime.strptime(args + ".2000", "%d.%m.%Y")
                except ValueError:
                    raise ChatError("Нужна дата ДД.ММ.")
                d["members"][str(uid)]["birthday"] = args
                return "Дата рождения сохранена в этой беседе."
            target, rest = self.resolve(message, args)
            if cmd == "день рождения":
                return (
                    self.name(target)
                    + ": "
                    + d["members"][str(target)].get("birthday", "не указана")
                )
            if cmd == "стата":
                return f"{self.name(target)}: {self.stats(target)} сообщений; за 1 / 7 / 30 дней: {self.stats(target,1)} / {self.stats(target,7)} / {self.stats(target,30)}"
            out = self.profile(target, cmd == "досье")
            if cmd == "досье":
                ledger = list(reversed(self.econ(target).get("ledger", [])))
                pages = max(1, (len(ledger) + 9) // 10)
                if rest and (not rest.isdigit() or not 1 <= int(rest) <= pages):
                    raise ChatError(f"Страница досье: 1–{pages}. Пример: досье @ник 2")
                page = int(rest or "1")
                out += f"\nИгровые операции · страница {page}/{pages}:\n" + "\n".join(
                    f"{datetime.fromtimestamp(x['ts'],timezone.utc):%d.%m %H:%M} · {x['reason']}: {x['money']:+} 🚬, {x['authority']:+} 🔥"
                    for x in ledger[(page - 1) * 10 : page * 10]
                )
                out += "\nВся доступная история: последние 200 операций с начала игрового учёта. Другие страницы: досье @ник 2. Личная переписка сюда не попадает."
            return out
        if cmd in ("брак", "отношения", "долг"):
            target, rest = self.resolve(message, args)
            if target == uid:
                raise ChatError("Выбери другого участника.")
            amount = 0
            if cmd == "долг":
                if not rest.isdigit() or not 1 <= int(rest) <= 100000000:
                    raise ChatError("Пример: долг @ник 500")
                amount = int(rest)
            elif str(uid) in d["pairs"] or str(target) in d["pairs"]:
                raise ChatError("Кто-то уже в паре. Сначала завершите отношения.")
            self.cooldown(uid, "proposal", 60)
            key = f"{cmd}:{target}"
            if d["proposals"].get(key, {}).get("until", 0) > self.now:
                raise ChatError("У участника уже есть предложение этого типа.")
            d["proposals"][key] = {
                "from": uid,
                "to": target,
                "kind": cmd,
                "amount": amount,
                "until": self.now + 86400,
            }
            return f"{self.name(target)}, {self.name(uid)} предлагает {cmd}{(' на '+str(amount)+' напасов (ты должник)') if amount else ''}. Для согласия: «{cmd} да». Срок — сутки."
        if cmd in ("брак да", "отношения да", "долг да"):
            kind = cmd.removesuffix(" да")
            key = f"{kind}:{uid}"
            p = d["proposals"].get(key)
            if not p or p["until"] <= self.now:
                raise ChatError("Действующего предложения нет.")
            if kind == "долг":
                d["debts"].append(
                    {
                        "id": uuid.uuid4().hex[:8],
                        "creditor": p["from"],
                        "debtor": uid,
                        "amount": p["amount"],
                        "paid": False,
                    }
                )
            else:
                if str(uid) in d["pairs"] or str(p["from"]) in d["pairs"]:
                    raise ChatError("Кто-то уже в паре.")
                pair = {"a": p["from"], "b": uid, "kind": kind, "since": self.now}
                d["pairs"][str(uid)] = pair
                d["pairs"][str(p["from"])] = pair
            del d["proposals"][key]
            return "Предложение принято."
        if cmd in ("развод", "расстаться"):
            pair = d["pairs"].get(str(uid))
            if not pair:
                raise ChatError("У тебя пока нет пары.")
            d["pairs"].pop(str(pair["a"]), None)
            d["pairs"].pop(str(pair["b"]), None)
            return "Отношения завершены."
        if cmd == "браки":
            return "Пары беседы:\n" + "\n".join(
                f"{self.name(v['a'])} ♥ {self.name(v['b'])} ({v['kind']})"
                for k, v in d["pairs"].items()
                if k == str(v["a"])
            )
        if cmd == "дай":
            target, rest = self.resolve(message, args)
            if not re.fullmatch(r"\d{1,9}", rest):
                raise ChatError("Пример: дай @ник 100")
            self.transfer(uid, target, int(rest))
            return f"Переведено {rest} напасов для {self.name(target)}."
        if cmd == "долги":
            return (
                "\n".join(
                    f"{v['id']}: {self.name(v['debtor'])} → {self.name(v['creditor'])}: {v['amount']}"
                    for v in d["debts"]
                    if not v["paid"] and uid in (v["debtor"], v["creditor"])
                )
                or "Долгов нет."
            )
        if cmd == "погасить долг":
            debt = next(
                (
                    v
                    for v in d["debts"]
                    if v["debtor"] == uid
                    and not v["paid"]
                    and (not args or v["id"] == args)
                ),
                None,
            )
            if not debt:
                raise ChatError("Нет такого долга.")
            self.transfer(uid, debt["creditor"], debt["amount"])
            debt["paid"] = True
            return "Долг погашен переводом напасов."
        if cmd == "работа":
            # Shared economy marker prevents claiming a separate salary in every group.
            e = self.econ(uid)
            if e.get("chat_work", {}).get("paid") is False:
                raise ChatError("Сначала забери зарплату за прошлую работу.")
            if self.now - e.get("chat_work", {}).get("started", -1e12) < 86400:
                raise ChatError("Работа доступна раз в сутки во всех чатах вместе.")
            e["chat_work"] = {
                "started": self.now,
                "ready": self.now + 1200,
                "paid": False,
            }
            return (
                "Помоги разгрузить кебабную. Через 20 минут: «зарплата» — 200 напасов."
            )
        if cmd == "зарплата":
            e = self.econ(uid)
            job = e.get("chat_work", {})
            if job.get("paid", True) or job.get("ready", 1e20) > self.now:
                raise ChatError("Зарплата пока не готова.")
            job["paid"] = True
            e["balance"] += 200
            return "Зарплата: +200 напасов."
        if cmd in ACTIONS:
            target, _ = self.resolve(message, args)
            if target == uid:
                raise ChatError("Выбери другого участника.")
            if cmd == "угостить кебабом":
                if self.econ(uid)["balance"] < 15:
                    raise ChatError("Кебаб стоит 15 напасов.")
                self.econ(uid)["balance"] -= 15
                self.econ(target)["kebabs"] += 1
                self.econ(target)["authority"] += 5
            return f"{self.name(uid)} {ACTIONS[cmd]} {self.name(target)}."
        if cmd == "вызвать на дуэль":
            target, _ = self.resolve(message, args)
            user = SimpleNamespace(
                id=target, first_name=self.name(target), is_bot=False
            )
            # Reuse existing battle flow and its callbacks, balances and expiry.
            proxy = SimpleNamespace(
                from_user=message.from_user,
                chat=message.chat,
                reply_to_message=SimpleNamespace(from_user=user),
                reply=message.reply,
            )
            await self.B.cmd_duel(proxy, CommandObject(command="duel", args="100"))
            return None
        if cmd in (
            "настройки чата",
            "правила",
            "приветствие",
            "антиспам",
            "молчуны",
            "события",
            "журнал",
            "общий сбор",
            "кик молчунов",
        ):
            if cmd == "правила" and not args:
                return settings["rules"]
            self.require(
                uid, "настройки чата" if cmd in ("молчуны", "события") else cmd
            )
            if cmd == "настройки чата":
                return f"Антиспам: {settings['antispam']}\nМолчуны: {settings['silent_days']} дней\nСобытия: {settings['events']}\nПравила: {settings['rules']}\nРанги: 0 Житель, 1 Смотрящий, 2 Бригадир, 3 Авторитет, 4 Правая рука, 5 Хозяин.\nСтатистика только по участникам и сообщениям, которых бот видел."
            if cmd == "журнал":
                return (
                    "\n".join(
                        f"{datetime.fromtimestamp(v['ts'],timezone.utc):%d.%m %H:%M} {self.name(v['actor'])}: {v['action']} → {self.name(v['target'])} {v['detail']}"
                        for v in d["audit"][-20:]
                    )
                    or "Журнал пуст."
                )
            if cmd in ("правила", "приветствие"):
                if not 1 <= len(args) <= 1000:
                    raise ChatError("Текст: 1–1000 символов.")
                settings["rules" if cmd == "правила" else "welcome"] = args
            elif cmd in ("антиспам", "события"):
                if args.casefold() not in ("вкл", "выкл"):
                    raise ChatError("Укажи вкл или выкл.")
                settings["antispam" if cmd == "антиспам" else "events"] = (
                    args.casefold() == "вкл"
                )
            elif cmd == "молчуны":
                if not args.isdigit() or not 7 <= int(args) <= 365:
                    raise ChatError("Срок: 7–365 дней.")
                settings["silent_days"] = int(args)
            elif cmd == "общий сбор":
                self.cooldown(uid, "gather", 3600)
                mentions = " ".join(
                    f'<a href="tg://user?id={k}">{html.escape(self.name(k)[:40])}</a>'
                    for k in self.active()[:30]
                )
                await message.answer(
                    html.escape(args[:500]) + "\n" + mentions, parse_mode="HTML"
                )
                self.log(uid, cmd)
                return None
            elif cmd == "кик молчунов":
                if args.casefold() != "подтвердить":
                    candidates = self.silent()[:10]
                    d["kick_preview"] = {
                        "actor": uid,
                        "until": self.now + 60,
                        "ids": candidates,
                    }
                    return (
                        "Будут проверены (до 10): "
                        + ", ".join(self.name(k) for k in candidates)
                        + "\nДля удаления: кик молчунов подтвердить"
                    )
                preview = d.pop("kick_preview", {})
                if preview.get("actor") != uid or preview.get("until", 0) < self.now:
                    raise ChatError("Сначала запроси свежий список.")
                done = []
                for key in preview["ids"]:
                    if key not in self.silent():
                        continue
                    try:
                        await self.moderate(message, "кик", int(key), "")
                        done.append(self.name(key))
                    except (ChatError, TelegramAPIError):
                        continue
                return "Исключены: " + (", ".join(done) or "никто")
            self.log(uid, cmd, detail=args)
            return "Настройки сохранены."
        if cmd in ("шипперим", "кто сегодня легенда", "кто лох"):
            people = self.active()
            if cmd == "шипперим":
                if len(people) < 2:
                    raise ChatError("Нужно хотя бы два известных участника.")
                a, b = random.sample(people, 2)
                return f"♥ {self.name(a)} + {self.name(b)}"
            if not people:
                raise ChatError("Пока некого выбирать.")
            rng = (
                random.Random(
                    str(self.cid)
                    + datetime.fromtimestamp(self.now, timezone.utc).date().isoformat()
                )
                if cmd == "кто сегодня легенда"
                else random
            )
            return f"{cmd}: {self.name(rng.choice(people))} 😄"
        if cmd == "совместимость":
            target, _ = self.resolve(message, args)
            key = ":".join(sorted([str(uid), str(target)])) + self.cid
            return f"♥ {self.name(uid)} + {self.name(target)}: {int(hashlib.sha256(key.encode()).hexdigest()[:8],16)%101}% (шутка)."
        if cmd == "пинг":
            return "Понг! Кумар на связи."
        if cmd == "данет":
            return random.choice(["Да, братан.", "Нет, братан."])
        if cmd == "шанс":
            return f"Шанс: {random.randint(0,100)}% (шутка, не прогноз)."
        if cmd == "монетка":
            return random.choice(["Орёл 🦅", "Решка 🪙"])
        if cmd == "рулетка":
            return random.choice(
                [
                    "Сорвал куш воображаемых напасов 😎",
                    "Сегодня без удачи. Баланс цел.",
                    "Ничего не выпало. Это шуточная рулетка.",
                ]
            )
        if cmd == "скажи":
            return args[:500] or "Что сказать?"
        if cmd == "предсказание":
            rng = random.Random(f"{self.cid}:{uid}:{int(self.now//86400)}")
            return rng.choice(
                [
                    "Сегодня тебя ждёт хороший разговор.",
                    "Не спеши тратить всё сразу.",
                    "Старый знакомый напомнит о себе.",
                    "Сначала кебаб, потом великие дела.",
                ]
            )
        raise ChatError("Команда не распознана. Напиши «помощь».")

    def help(self, category=""):
        if not category:
            return "📚 Помощь Кумара\nВыбери категорию. Команды с @ником работают и реплаем. Учёт начинается, когда бот видит участника. Ранги действуют только в этой группе."
        key = next((k for k in HELP if k.casefold() == category.casefold()), None)
        if not key:
            raise ChatError("Нет такой категории. Напиши «помощь».")
        return (
            key
            + "\n\n"
            + "\n".join(f"{c} — {desc}. Пример: {c}" for c, desc in HELP[key])
        )


def help_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=name, callback_data=f"chathelp:{i}")]
            for i, name in enumerate(HELP)
        ]
    )


class ChatRuntime(BaseMiddleware):
    """Observe group traffic before existing handlers; pass unrelated input through."""

    def __init__(self, B):
        self.B = B
        self.locks = {}
        self.flood = {}
        self.dirty = False
        self.task = None

    def lock(self, cid):
        return self.locks.setdefault(str(cid), asyncio.Lock())

    async def save(self):
        self.dirty = False
        try:
            await self.B.save_memory_to_storage(reason="Помощник беседы")
        except BaseException:
            self.dirty = True
            raise

    async def start(self, **kwargs):
        self.task = asyncio.create_task(self.flush_loop())

    async def close(self, **kwargs):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        if self.dirty:
            await self.save()

    async def flush_loop(self):
        while True:
            await asyncio.sleep(30)
            if self.dirty:
                try:
                    await self.save()
                except Exception:
                    logging.exception("Chat activity persistence failed")

    async def welcome(self, assistant, bot, user):
        if user.is_bot:
            return
        old = assistant.data["members"].get(str(user.id), {})
        recent = old.get("joined") and assistant.now - old["joined"] < 60
        assistant.see(user, joined=not recent)
        if recent:
            return
        settings = assistant.data["settings"]
        text = settings["welcome"].replace("{имя}", user.full_name)
        await bot.send_message(
            int(assistant.cid),
            text
            + "\n\n"
            + assistant.profile(user.id)
            + "\n\nПравила: "
            + settings["rules"],
            parse_mode=None,
        )

    async def membership(self, event):
        if event.chat.type not in ("group", "supergroup"):
            return
        async with self.lock(event.chat.id):
            assistant = ChatAssistant(self.B, event.chat.id)
            old, new = event.old_chat_member, event.new_chat_member
            joined = new.status in ("member", "administrator", "creator") or (
                new.status == "restricted" and new.is_member
            )
            if new.user.is_bot:
                if new.user.id != event.bot.id:
                    return
                if (
                    joined
                    and old.status in ("left", "kicked")
                    and not event.from_user.is_bot
                ):
                    assistant.see(event.from_user)
                    if not any(v == 5 for v in assistant.data["ranks"].values()):
                        assistant.data["ranks"][str(event.from_user.id)] = 5
                        assistant.log(
                            event.from_user.id, "приглашение бота: хозяин района"
                        )
                        self.dirty = True
                        await self.save()
                        try:
                            await event.bot.send_message(
                                event.chat.id,
                                f"{event.from_user.full_name} — Хозяин района этой беседы. "
                                "Напиши «помощь».",
                                parse_mode=None,
                            )
                        except TelegramAPIError:
                            logging.warning("Could not announce group owner")
            elif joined:
                # Promotions must not reset join dates or produce welcomes.
                entered = old.status in ("left", "kicked") or (
                    old.status == "restricted" and not old.is_member
                )
                if entered:
                    try:
                        await self.welcome(assistant, event.bot, new.user)
                    except TelegramAPIError:
                        logging.warning("Could not send group welcome")
                else:
                    assistant.see(new.user)
            else:
                member = assistant.data["members"].get(str(new.user.id))
                if member:
                    member["present"] = False
            self.dirty = True
            await self.save()

    async def callback(self, query):
        if not query.message or query.message.chat.type not in ("group", "supergroup"):
            await query.answer("Меню доступно в группе.")
            return
        try:
            index = int(query.data.split(":", 1)[1])
            if not 0 <= index < len(HELP):
                raise ValueError
        except (ValueError, IndexError):
            await query.answer("Открой «помощь» заново.")
            return
        await query.answer()
        assistant = ChatAssistant(self.B, query.message.chat.id)
        await query.message.answer(
            assistant.help(list(HELP)[index]),
            reply_markup=help_keyboard(),
            parse_mode=None,
        )

    async def spam(self, assistant, message):
        if not assistant.data["settings"]["antispam"] or assistant.rank(
            message.from_user.id
        ):
            return False
        now = assistant.now
        key = (message.chat.id, message.from_user.id)
        entry = self.flood.setdefault(key, {"times": [], "texts": [], "warned": -1e12})
        entry["times"] = [t for t in entry["times"] if now - t < 10] + [now]
        text = " ".join((message.text or message.caption or "").casefold().split())
        if message.photo:
            text += ":photo:" + message.photo[-1].file_unique_id
        if message.sticker:
            text += ":sticker:" + message.sticker.file_unique_id
        digest = hashlib.sha256(text.encode()).hexdigest() if text else None
        entry["texts"] = [(t, h) for t, h in entry["texts"] if now - t < 60]
        if digest:
            entry["texts"].append((now, digest))
        blocked = len(entry["times"]) >= 8 or (
            digest and sum(h == digest for _, h in entry["texts"]) >= 3
        )
        entry["times"] = entry["times"][-8:]
        entry["texts"] = entry["texts"][-30:]
        if len(self.flood) > 10000:
            self.flood = {
                k: v for k, v in self.flood.items() if v["times"][-1] > now - 60
            }
        if not blocked:
            return False
        try:
            member = await message.bot.get_chat_member(
                message.chat.id, message.from_user.id
            )
        except TelegramAPIError:
            # Without membership verification, do not punish anyone.
            return False
        if member.status in ("creator", "administrator"):
            return False
        deleted = False
        try:
            await message.delete()
            deleted = True
        except TelegramAPIError:
            pass
        if now - entry["warned"] >= 60:
            entry["warned"] = now
            assistant.warn(
                0,
                message.from_user.id,
                "Антифлуд: 8 сообщений за 10 секунд или 3 одинаковых за минуту",
            )
            await message.answer(
                "Не флуди, братан. Предупреждение записано."
                + (
                    ""
                    if deleted
                    else " Для удаления сообщений боту нужны права администратора."
                ),
                parse_mode=None,
            )
        return True

    async def __call__(self, handler, message, data):
        if (
            message.chat.type not in ("group", "supergroup")
            or not message.from_user
            or message.sender_chat
        ):
            return await handler(message, data)
        async with self.lock(message.chat.id):
            assistant = ChatAssistant(self.B, message.chat.id)
            if message.migrate_to_chat_id:
                store = self.B.get_global_data().setdefault("chat_assistant", {})
                store.setdefault(str(message.migrate_to_chat_id), assistant.data)
                store.pop(str(message.chat.id), None)
                self.dirty = True
                await self.save()
                return
            if message.new_chat_members:
                for user in message.new_chat_members:
                    if user.is_bot:
                        # The my_chat_member update assigns the inviter's rank.
                        continue
                    try:
                        await self.welcome(assistant, message.bot, user)
                    except TelegramAPIError:
                        logging.warning("Could not send group welcome")
                self.dirty = True
                await self.save()
                return
            if message.left_chat_member:
                member = assistant.data["members"].get(str(message.left_chat_member.id))
                if member:
                    member["present"] = False
                self.dirty = True
                await self.save()
                return
            if message.from_user.is_bot:
                return await handler(message, data)
            if message.message_id in assistant.data.get("seen_ids", []):
                return
            if message.reply_to_message and message.reply_to_message.from_user:
                # A historical reply supplies identity, not evidence of current membership.
                user = message.reply_to_message.from_user
                if str(user.id) not in assistant.data["members"]:
                    assistant.see(user)
            self.dirty = True
            if await self.spam(assistant, message):
                await self.save()
                return
            assistant.count(message)
            cmd, args = parse(message.text)
            if cmd:
                try:
                    result = await assistant.execute(message, cmd, args)
                    # Commit economy/moderation state before sending a confirmation.
                    await self.save()
                    if result:
                        for offset in range(0, len(result), 3500):
                            await message.answer(
                                result[offset : offset + 3500],
                                parse_mode=None,
                                reply_markup=(
                                    help_keyboard() if cmd == "помощь" else None
                                ),
                            )
                except ChatError as exc:
                    await self.save()
                    await message.answer(str(exc), parse_mode=None)
                except TelegramAPIError:
                    await self.save()
                    await message.answer(
                        "Telegram не выполнил действие. Проверь права бота и участника; "
                        "для мутов нужна супергруппа и право ограничивать участников.",
                        parse_mode=None,
                    )
                return
            settings = assistant.data["settings"]
            if (
                settings["events"]
                and assistant.now - assistant.data.get("last_event", 0) >= 21600
                and random.random() < 0.01
            ):
                assistant.data["last_event"] = assistant.now
                await message.answer(
                    random.choice(
                        [
                            "🌯 Событие района: какой кебаб вы бы добавили в меню?",
                            "🎤 Микрофон района: расскажите самый смешной случай за неделю.",
                            "🏙 Сбор у подъезда: назовите легенду этой беседы и объясните почему.",
                        ]
                    ),
                    parse_mode=None,
                )
        return await handler(message, data)


def register(dp, B):
    runtime = ChatRuntime(B)
    dp.message.outer_middleware(runtime)
    dp.my_chat_member.register(runtime.membership)
    dp.chat_member.register(runtime.membership)
    dp.callback_query.register(runtime.callback, F.data.startswith("chathelp:"))
    dp.startup.register(runtime.start)
    dp.shutdown.register(runtime.close)
    return runtime
