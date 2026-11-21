"""KUMAR OS — personal control panel inside the existing Kumar bot.

Premium tech UI: graphite / neon-green, minimal emoji, card layout.
Registers handlers with callback prefix ``kumar_os:``.
"""
from __future__ import annotations

import html
import time
from typing import Any

from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from kumar_os_plans import (
    PLAN_FREE,
    PLAN_PRO,
    PLAN_ULTRA,
    PLAN_LABELS,
    PRO_PRICE,
    MODULES,
    FEATURES,
    TRIGGERS,
    CONDITIONS,
    ACTIONS,
    get_limits, profile_limits,
)
from kumar_os_roles import is_system_owner, resolve_os_role, ROLE_OWNER, ROLE_ADMIN
from kumar_os_admin import (
    system_overview, list_users, user_card, admin_change_plan, admin_set_role, list_admins,
    analytics_snapshot, system_health, get_feature_flags, set_feature_flag,
    queue_broadcast, run_broadcast, set_admin_note, admin_update_permissions,
)
from kumar_os_audit import list_audit
from kumar_os_analytics import collect_account_analytics
from kumar_os_roles import has_permission, PERMISSIONS, get_admin_permissions
from kumar_os_modules import (
    list_module_cards,
    model_snapshot,
    account_summary,
    backend_hint,
)
from kumar_os_core import (
    ensure_os_fields,
    get_plan,
    get_plan_label,
    set_plan,
    check_access,
    has_os_access,
    check_module,
    set_module,
    log_action,
    record_open,
    get_history,
    get_settings,
    update_setting,
    list_available_modules,
    list_features,
    add_automation,
    toggle_automation,
    delete_automation,
    get_stats_summary,
    purchase_pro,
    PurchaseError,
    admin_set_plan,
    get_purchase_log,
    owns_pro_or_higher,
    update_automation,
    record_automation_run,
)

from kumar_os_roles import OWNER_TELEGRAM_ID as OWNER_ID

# Visual constants
HR = "────────────────────────"
HR_THIN = "· · · · · · · · · · · ·"
NEON = "▸"  # subtle accent instead of heavy emoji


def _on(v: bool) -> str:
    return "ON" if v else "OFF"


def _plan_tag(plan: str) -> str:
    tags = {
        PLAN_FREE: "FREE",
        PLAN_PRO: "PRO",
        PLAN_ULTRA: "ULTRA",
    }
    return tags.get(plan, "FREE")


def _plan_card(plan: str) -> str:
    if plan == PLAN_ULTRA:
        return (
            f"<b>ULTRA</b>\n"
            f"Эксклюзивный уровень доступа.\n"
            f"Для получения — @mcvixer"
        )
    if plan == PLAN_PRO:
        return (
            f"<b>PRO</b>\n"
            f"Расширенный доступ к KUMAR OS.\n"
            f"Разблокировано за {PRO_PRICE:,} напасов"
        )
    return (
        f"<b>FREE</b>\n"
        f"Базовый доступ к экосистеме Кумара"
    )


from kumar_os_panels import PersonalPanels, button, panel, date
from kumar_os_state import QUICK, observe, notify
from kumar_os_access import unavailable
from kumar_os_automations import execute, matches
from kumar_os_admin import target_ids_for_segment, admin_toggle_module

class KumarOSManager(PersonalPanels):
    def __init__(self, dp, app):
        self._confirmations = {}
        self._plan_reasons = {}
        self._user_filters = {}
        self._audit_filters = {}
        self._clicks = {}
        self.dp = dp
        self.app = app
        self._pending_auto: dict[int, dict] = {}  # user_id -> wizard state
        self._PENDING_TTL = 600  # seconds
        self._analytics_cache: dict[tuple[int, int], tuple[float, dict]] = {}
        self._admin_user_query: dict[int, str] = {}
        self._admin_user_plan_filter: dict[int, str] = {}

        dp.callback_query.register(self.callback_handler, F.data.startswith("kumar_os:"))
        dp.message.register(self.cmd_kumar_os, Command("kumaros", "os", "кумарос"))
        dp.message.register(self.cmd_os_identity, Command("osid"))
        dp.message.register(self.cmd_grant_ultra, Command("grantultra"))
        dp.message.register(self.cmd_os_admin, Command("osadmin", "osplan"))
        dp.message.register(self.on_auto_text, F.text)

    # ------------------------------------------------------------------
    # Host bridge
    # ------------------------------------------------------------------

    def _econ(self, user_id: int, name: str | None = None) -> dict:
        e = self.app.get_user_economy(user_id, name)
        ensure_os_fields(e, user_id)
        return e

    async def _save(self, reason: str = "KUMAR OS") -> None:
        if reason.startswith(("os_admin","os_cap","os_buy")):
            getattr(self.app,"_os_directory_cache",{}).clear()
        await self.app.save_memory_to_storage(reason=reason)

    def _is_admin(self, user_id: int) -> bool:
        econ = self._econ(user_id)
        return resolve_os_role(user_id, econ, self.app) in (ROLE_OWNER, ROLE_ADMIN)

    def _has_perm(self, user_id: int, perm: str) -> bool:
        econ = self._econ(user_id)
        return has_permission(user_id, econ, perm, self.app)

    def _purge_stale_pending(self) -> None:
        now = time.time()
        dead = [uid for uid, st in self._pending_auto.items()
                if now - float(st.get("_ts", now)) > self._PENDING_TTL]
        for uid in dead:
            self._pending_auto.pop(uid, None)


    def _name(self, user: types.User) -> str:
        try:
            return html.escape(self.app.get_player_name(user))
        except Exception:
            return html.escape(user.first_name or "User")

    async def _edit(self, message: types.Message, text: str, kb: InlineKeyboardMarkup) -> None:
        """Edit in place; fallback to answer if message is gone / not editable."""
        try:
            await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            try:
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Shared nav rows
    # ------------------------------------------------------------------

    def _nav(self, *, home: bool = True) -> list[list[InlineKeyboardButton]]:
        row = [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]
        if home:
            row.append(InlineKeyboardButton(text="Kumar", callback_data="menu:main"))
        return [row]

    # ------------------------------------------------------------------
    # Screens
    # ------------------------------------------------------------------

    def render_main(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        blocked = unavailable(self.app, user.id, "main")
        if blocked:
            return panel("KUMAR OS", [blocked], [])
        plan = get_plan(econ, user.id)
        role = resolve_os_role(user.id, econ, self.app)
        limits = profile_limits(econ)
        cards = list_module_cards(econ, user.id)
        active = sum(c["enabled"] for c in cards)
        available = sum(c["allowed"] for c in cards)
        unread = sum(not i["read"] for i in econ["os_inbox"])
        previous = econ["os_stats"].get("last_open_ts")
        username = getattr(user, "username", None)
        if hasattr(user,"username"):
            econ["os_username"] = username or ""
        lines = [f"Привет, <b>{self._name(user)}</b>!", f"{PLAN_LABELS[plan]} · {role.upper()}",
                 f"Баланс · {int(econ.get('balance') or 0):,} напасов"]
        if not econ["os_settings"]["compact_mode"]:
            lines.extend([f"Модули · {active} включено, {available} доступно",
                f"Сценарии · {len(econ['os_automations'])} из {limits['max_automations'] if has_os_access(econ,'automation_builder') else 0}",
                "Личный аккаунт · " + ("подключён" if account_summary(self.app, user.id)["connected"] else "без подключения"),
                "ИИ · " + ("есть модели" if getattr(self.app, "ACTIVE_MODELS", []) else "нет данных о моделях"),
                f"Предыдущий вход · {date(previous)}", f"Доступные функции · {sum(x[2] for x in list_features(econ))} из {len(FEATURES)}"])
        record_open(econ)
        rows = [[button("🧠 ИИ-центр", "ai"), button("🧩 Модули", "modules")],
                [button("⚡ Автоматизации", "autos"), button("👤 Мой аккаунт", "accounts")],
                [button("📊 Аналитика", "stats"), button(f"🔔 Уведомления · {unread}", "inbox")],
                [button("💎 Подписка", "plan"), button("📜 История", "history")],
                [button("⚙ Настройки", "settings"), button("🆘 Помощь", "support")]]
        fav = [button(QUICK[k], k) for k in econ["os_favorites"] if k in QUICK]
        if fav:
            rows.insert(0, fav[:4])
        if role == ROLE_OWNER or role == ROLE_ADMIN and any(self._has_perm(user.id,p) for p in PERMISSIONS):
            rows.append([button("🛡 ADMIN CONTROL CENTER", "admin")])
        rows.append([InlineKeyboardButton(text="← Меню Кумара", callback_data="menu:main")])
        return "<b>KUMAR OS 3.0</b>\n\n" + "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_plan(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        plan = get_plan(econ, user.id)
        bal = int(econ.get("balance", 0))
        plan_ts = float(econ.get("os_plan_ts") or 0)
        since = "—"
        if plan_ts > 0 and plan != PLAN_FREE:
            days = max(0, int((time.time() - plan_ts) / 86400))
            since = date(plan_ts)

        text = (
            f"<b>МОЙ ТАРИФ</b>\n"
            f"{HR}\n"
            f"{_plan_card(plan)}\n\n"
            f"Chat Analytics: <b>FREE</b> на любом тарифе (при подключённом аккаунте)\n"
            f"Активен с          <code>{since}</code>\n"
            f"Баланс             <code>{bal:,}</code> нап.\n"
            f"{HR_THIN}\n"
        )

        rows: list[list[InlineKeyboardButton]] = []
        if plan == PLAN_FREE:
            text += f"Доступно обновление до <b>PRO</b> за {PRO_PRICE:,} напасов."
            rows.append([InlineKeyboardButton(
                text=f"Разблокировать PRO · {PRO_PRICE:,}",
                callback_data="kumar_os:buy_pro",
            )])
        elif plan == PLAN_PRO:
            text += "Следующий уровень — <b>ULTRA</b> (по запросу)."
            rows.append([InlineKeyboardButton(text="ULTRA", callback_data="kumar_os:ultra_info")])
        else:
            text += "Максимальный уровень доступа."

        if plan != PLAN_ULTRA:
            rows.append([InlineKeyboardButton(text="Запросить ULTRA",url="https://t.me/mcvixer")])
        rows.append([InlineKeyboardButton(text="Сравнение тарифов", callback_data="kumar_os:compare")])
        rows.append([button("История тарифа", "plan_history")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_compare(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        cur = _plan_tag(get_plan(econ, user.id))

        text = (
            f"<b>СРАВНЕНИЕ ТАРИФОВ</b>\n"
            f"{HR}\n"
            f"<b>FREE</b>  ·  базовый доступ\n"
            f"  настройки · базовый ИИ · Chat Analytics · память · голос · медиа\n\n"
            f"<b>PRO</b>  ·  {PRO_PRICE:,} напасов (разово)\n"
            f"  AI Search · RP Engine · Account Manager · AutoPilot\n"
            f"  выбор моделей · до {get_limits(PLAN_PRO)['max_automations']} сценариев\n\n"
            f"<b>ULTRA</b>  ·  только через @mcvixer\n"
            f"  всё из PRO · до {get_limits(PLAN_ULTRA)['max_automations']} сценариев\n"
            f"  приоритетный режим\n"
            f"{HR_THIN}\n"
            f"Текущий уровень: <code>{cur}</code>"
        )
        rows: list[list[InlineKeyboardButton]] = []
        if get_plan(econ, user.id) == PLAN_FREE:
            rows.append([InlineKeyboardButton(
                text=f"Разблокировать PRO · {PRO_PRICE:,}",
                callback_data="kumar_os:buy_pro",
            )])
        rows.append([InlineKeyboardButton(text="← Тариф", callback_data="kumar_os:plan")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_modules(self, user):
        return self.personal_panel(user, ["kumar_os","modules"])

    async def render_chat_analytics(self, user: types.User, days: int = 7) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        if not check_module(econ, "chat_analytics"):
            return ("<b>📊 CHAT ANALYTICS</b>\n\nМодуль выключен. Включи его в каталоге модулей — он бесплатный.", InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Включить модуль", callback_data="kumar_os:mod:chat_analytics:1")], [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]]))
        manager = getattr(self.app, "ACCOUNT_AI", None)
        if manager is None or user.id not in getattr(manager, "clients", {}):
            info = account_summary(self.app, user.id)
            status = "Аккаунт подключён, но личный режим не запущен." if info.get("connected") else "Telegram-аккаунт ещё не подключён."
            body = ("<b>📊 CHAT ANALYTICS · FREE</b>\n" + HR + "\n" + status + "\n\n" +
                    "1. Открой «Аккаунты».\n2. Проверь наличие ранее подключённого аккаунта.\n3. Запусти личный режим Кумара.\n4. Вернись сюда и нажми «Обновить аналитику».\n\n" +
                    "Аналитика считает только количество и активность сообщений. Текст переписок не читается и не сохраняется.")
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👤 Открыть аккаунты", callback_data="kumar_os:accounts")], [InlineKeyboardButton(text="↻ Обновить аналитику", callback_data=f"kumar_os:chat_analytics:{days}")], [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]])
            return body, kb
        key = (user.id, days)
        cached = self._analytics_cache.get(key)
        if cached and time.time() - cached[0] < 60:
            data = cached[1]
        else:
            try:
                data = await collect_account_analytics(manager, user.id, days)
                observe(econ,"chat_analytics")
                self._analytics_cache[key] = (time.time(), data)
            except Exception as exc:
                observe(econ,"chat_analytics",False)
                body = "<b>📊 CHAT ANALYTICS</b>\n\nНе удалось получить статистику. Проверь, запущен ли аккаунт."
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="↻ Повторить", callback_data=f"kumar_os:chat_analytics:{days}")], [InlineKeyboardButton(text="← Аккаунты", callback_data="kumar_os:accounts")]])
                return body, kb
        lines = ["<b>📊 CHAT ANALYTICS · FREE</b>", f"Период: <b>{days} дн.</b>", HR,
                 f"Сообщений в выборке: <b>{data['total']}</b>", f"Входящие: <b>{data['incoming']}</b>",
                 f"Исходящие: <b>{data['outgoing']}</b>", f"С медиа: <b>{data['media']}</b>",
                 f"Активных чатов: <b>{data['active_chats']}</b>", HR, "<b>Самые активные чаты</b>"]
        for i, item in enumerate(data["top_chats"], 1):
            lines.append(f"{i}. {html.escape(item['title'])} — <b>{item['total']}</b>")
        if not data["top_chats"]:
            lines.append("За выбранный период сообщений не найдено.")
        lines.extend([HR, "Активность по дням (UTC)"] + [f"{d} · {n}" for d,n in sorted(data["daily"].items())[-7:]])
        lines.append(f"Предыдущий период в той же выборке: {data['previous']}. Разница: {data['total']-data['previous']:+d}.")
        lines.extend([HR, f"Выборка: {html.escape(data['sample_limit'])}.", "Это оценка по последним сообщениям доступных чатов, не полный архив.", "Текст сообщений не читается и не сохраняется."])
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Сегодня", callback_data="kumar_os:chat_analytics:1"), InlineKeyboardButton(text="7 дней", callback_data="kumar_os:chat_analytics:7"), InlineKeyboardButton(text="30 дней", callback_data="kumar_os:chat_analytics:30")], [InlineKeyboardButton(text="↻ Обновить", callback_data=f"kumar_os:chat_analytics:{days}")], [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]])
        return "\n".join(lines), kb


    def render_settings(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        s = get_settings(econ)
        notify = _on(bool(s.get("notify_os")))
        compact = _on(bool(s.get("compact_mode")))
        style = html.escape(str(s.get("ai_style", "default")))

        text = (
            f"<b>НАСТРОЙКИ</b>\n"
            f"{HR}\n"
            f"Уведомления OS     <code>{notify}</code>\n"
            f"Компактный вид     <code>{compact}</code>\n"
            f"Стиль ИИ           <code>{style}</code>\n"
        )
        if not check_access(econ, "advanced_ai"):
            text += "\nВыбор моделей и резервная модель доступны с PRO."

        rows: list[list[InlineKeyboardButton]] = [
            [InlineKeyboardButton(
                text=f"Уведомления · {'OFF' if s.get('notify_os') else 'ON'}",
                callback_data=f"kumar_os:set:notify_os:{0 if s.get('notify_os') else 1}",
            )],
            [InlineKeyboardButton(
                text=f"Компакт · {'OFF' if s.get('compact_mode') else 'ON'}",
                callback_data=f"kumar_os:set:compact_mode:{0 if s.get('compact_mode') else 1}",
            )],
        ]
        if check_access(econ, "advanced_ai"):
            rows.append([
                InlineKeyboardButton(text="default", callback_data="kumar_os:set:ai_style:default"),
                InlineKeyboardButton(text="short", callback_data="kumar_os:set:ai_style:short"),
                InlineKeyboardButton(text="detailed", callback_data="kumar_os:set:ai_style:detailed"),
            ])
        rows.extend([[button("Быстрые действия", "quick"), button("Резервная копия", "backup")], [button("Центр обновлений","updates")]])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_stats(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        st = get_stats_summary(econ)
        plan_since = float(st.get("plan_since") or 0)
        since_str = "—"
        if plan_since > 0:
            days = max(0, int((time.time() - plan_since) / 86400))
            since_str = f"{days} дн."

        text = (
            f"<b>СТАТИСТИКА</b>\n"
            f"{HR}\n"
            f"Тариф              <code>{_plan_tag(st.get('plan', 'free'))}</code>\n"
            f"С              <code>{since_str}</code>\n"
            f"Открытий панели    <code>{st.get('opens', 0)}</code>\n"
            f"Переключений       <code>{st.get('module_toggles', 0)}</code>\n"
            f"Модулей ON         <code>{st.get('modules_on', 0)}</code>\n"
            f"История            <code>{st.get('history_len', 0)}</code>\n"
            f"Автоматизации      <code>{st.get('automations', 0)}</code>\n"
            f"Запуски авто       <code>{st.get('automations_run', 0)}</code>\n"
        )


        for key, entry in econ["os_metrics"].items():
            label = MODULES.get(key, {}).get("title", {"ai_chat":"ИИ в чате", "ai_automation":"ИИ в сценариях"}.get(key, key))
            text += f"\n{html.escape(label)} · {entry['ok']} успешно, {entry['errors']} ошибок · {date(entry['last'])}"
        if not econ["os_metrics"]:
            text += "\nЗапусков с момента обновления пока нет."
        rows = [[button("Активность по дням", "daily"), button("Аналитика чатов", "chat_analytics:7")], *self._nav()]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_history(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        hist = get_history(econ, limit=24 if check_access(econ,"extended_stats") else 5)
        lines = [
            f"<b>ИСТОРИЯ</b>\n"
            f"{HR}"
        ]
        if not hist:
            lines.append("<code>пусто</code>")
        else:
            for entry in reversed(hist):
                ts = float(entry.get("ts") or 0)
                tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
                action = html.escape(str(entry.get("action", ""))[:50])
                lines.append(f"<code>{tstr}</code>  {action}")

        if not check_access(econ, "extended_stats"):
            lines.append(f"\nполная история — PRO")

        lines.append(HR)
        rows = self._nav()
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    @staticmethod
    def _model_key(model):
        import hashlib
        return hashlib.sha256(model.encode()).hexdigest()[:12]

    def render_ai_center(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        s = get_settings(econ)
        plan = get_plan(econ, user.id)
        limits = profile_limits(econ)
        snap = model_snapshot(self.app)
        style = html.escape(str(s.get("ai_style", "default")))
        primary = html.escape(str(s.get("primary_model") or snap.get("last_working") or "auto"))
        backup = html.escape(str(s.get("backup_model") or "—"))
        failover = _on(bool(s.get("auto_failover", True)))
        mem = _on(bool(s.get("memory_enabled", True)))
        models = snap.get("text_models") or []
        models_line = ", ".join(html.escape(m) for m in models[:4]) or "не обнаружены"

        text = (
            f"<b>ИИ-ЦЕНТР</b>\n"
            f"{HR}\n"
            f"Стиль              <code>{style}</code>\n"
            f"Память             <code>{mem}</code>\n"
            f"Основная модель    <code>{primary}</code>\n"
            f"Резервная модель   <code>{backup}</code>\n"
            f"Auto-failover      <code>{failover}</code>\n"
            f"{HR_THIN}\n"
            f"Доступные модели:\n<code>{models_line}</code>\n"
        )
        personal = econ["os_metrics"].get("ai_chat",{})
        text += "\nПоследний успешный запрос в чате · " + date(personal.get("last_ok")) + "\n"
        for model in models[:6]:
            text += f"• {html.escape(model)} · Gemini · текст · {html.escape(snap['status'].get(model,'нет данных о последнем вызове'))}\n"
        if snap.get("last_working"):
            text += f"Последняя рабочая: <code>{html.escape(str(snap['last_working']))}</code>\n"
        if not limits.get("model_select"):
            text += f"\nВыбор моделей — PRO"

        rows: list[list[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton(text="default", callback_data="kumar_os:set:ai_style:default"),
                InlineKeyboardButton(text="short", callback_data="kumar_os:set:ai_style:short"),
                InlineKeyboardButton(text="detailed", callback_data="kumar_os:set:ai_style:detailed"),
            ],
            [InlineKeyboardButton(
                text=f"Память · {'OFF' if s.get('memory_enabled', True) else 'ON'}",
                callback_data=f"kumar_os:set:memory_enabled:{0 if s.get('memory_enabled', True) else 1}",
            )],
        ]
        if limits.get("model_select") and models:
            # primary model buttons (up to 3)
            row = []
            for m in models[:6]:
                short = m.replace("gemini-", "g-")[:18]
                row.append(InlineKeyboardButton(
                    text=short,
                    callback_data=f"kumar_os:pick:primary_model:{self._model_key(m)}",
                ))
            if row:
                rows.extend(row[i:i+2] for i in range(0,len(row),2))
            if limits.get("backup_model") and len(models) > 1:
                row2 = []
                for m in models[:6]:
                    short = m.replace("gemini-", "g-")[:18]
                    row2.append(InlineKeyboardButton(
                        text=f"b:{short}",
                        callback_data=f"kumar_os:pick:backup_model:{self._model_key(m)}",
                    ))
                if row2:
                    rows.extend(row2[i:i+2] for i in range(0,len(row2),2))
            if limits.get("auto_failover"):
                rows.append([InlineKeyboardButton(
                    text=f"Failover · {'OFF' if s.get('auto_failover', True) else 'ON'}",
                    callback_data=f"kumar_os:set:auto_failover:{0 if s.get('auto_failover', True) else 1}",
                )])
        elif not limits.get("model_select"):
            rows.append([InlineKeyboardButton(text="Разблокировать PRO", callback_data="kumar_os:buy_pro")])

        rows.append([button("Личная память", "memory")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_accounts(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        info = account_summary(self.app, user.id)
        mod_on = check_module(econ, "account_manager")
        conn = "YES" if info.get("connected") else "NO"
        en = "да" if user.id in getattr(getattr(self.app,"ACCOUNT_AI",None),"clients",{}) else "нет"
        text = (
            f"<b>АККАУНТЫ</b>\n"
            f"{HR}\n"
            f"Модуль Account Manager  <code>{_on(mod_on)}</code>\n"
            f"Сессия подключена       <code>{conn}</code>\n"
            f"Клиент запущен          <code>{en}</code>\n"
            f"{HR_THIN}\n"
            "Существующую сессию можно проверить, запустить и отключить."
        )
        rows = [[InlineKeyboardButton(text="Управление подключением", callback_data="menu:account_ai")],
                [button("Chat Analytics", "chat_analytics:7")]]
        if has_os_access(econ, "pro_modules") and not mod_on:
            rows.append([InlineKeyboardButton(
                text="Включить Account Manager",
                callback_data="kumar_os:mod:account_manager:1",
            )])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_autos(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        if not has_os_access(econ, "automation_builder"):
            text = (
                f"<b>АВТОМАТИЗАЦИИ</b>\n"
                f"{HR}\n"
                f"Конструктор: триггер → условие → действие.\n\n"
                f"Доступно с тарифа <b>PRO</b>."
            )
            rows = [
                [InlineKeyboardButton(text=f"Разблокировать PRO · {PRO_PRICE:,}", callback_data="kumar_os:buy_pro")],
                *self._nav(),
            ]
            return text, InlineKeyboardMarkup(inline_keyboard=rows)

        limits = profile_limits(econ)
        autos = econ.get("os_automations") or []
        lines = [
            f"<b>АВТОМАТИЗАЦИИ</b>",
            f"сценариев <code>{len(autos)}/{limits.get('max_automations', 2)}</code>",
            HR,
        ]
        rows: list[list[InlineKeyboardButton]] = []

        if not autos:
            lines.append("<code>нет сценариев</code>")
        else:
            for a in autos[:30]:
                en = _on(bool(a.get("enabled")))
                name = html.escape(str(a.get("name", "?"))[:28])
                tr = a.get("trigger") if isinstance(a.get("trigger"), dict) else {"type": str(a.get("trigger", "")), "value": ""}
                cd = a.get("condition") if isinstance(a.get("condition"), dict) else {"type": "always", "value": ""}
                ac = a.get("action") if isinstance(a.get("action"), dict) else {"type": "notify", "value": str(a.get("action", ""))}
                tr_l = TRIGGERS.get(tr.get("type", ""), tr.get("type", "?"))
                ac_l = ACTIONS.get(ac.get("type", ""), ac.get("type", "?"))
                lines.append(
                    f"<code>{en:3}</code>  <b>{name}</b>  runs:{int(a.get('runs') or 0)}\n"
                    f"     {html.escape(tr_l)} → {html.escape(ac_l)}"
                )
                aid = a.get("id", "")
                rows.append([
                    InlineKeyboardButton(
                        text=f"{'OFF' if a.get('enabled') else 'ON'} · {name[:14]}",
                        callback_data=f"kumar_os:auto_tog:{aid}",
                    ),
                    InlineKeyboardButton(text="Журнал", callback_data=f"kumar_os:auto_log:{aid}"),
                    InlineKeyboardButton(text="Удал.", callback_data=f"kumar_os:auto_del:{aid}"),
                ])

        lines.append(HR)
        rows.append([InlineKeyboardButton(text="Новый сценарий", callback_data="kumar_os:auto_new")])
        rows.extend(self._nav())
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_auto_log(self, user: types.User, auto_id: str) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        auto = next((a for a in (econ.get("os_automations") or []) if a.get("id") == auto_id), None)
        if not auto:
            return self.render_autos(user)
        name = html.escape(str(auto.get("name", "?")))
        lines = [f"<b>ЖУРНАЛ</b>  {name}", HR, f"Успехов: {auto.get('runs',0)} · ошибок: {auto.get('errors',0)}", "Последний запуск · "+date(auto.get("last_run_ts"))]
        log = auto.get("run_log") or []
        if not log:
            lines.append("<code>срабатываний ещё не было</code>")
        else:
            for e in reversed(log[-10:]):
                ts = float(e.get("ts") or 0)
                tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
                lines.append(f"<code>{tstr}</code>  {html.escape(str(e.get('note', '')))}")
        lines.append(HR)
        rows = [
            [button("Редактировать сценарий", "auto_edit:"+auto_id)],
            [InlineKeyboardButton(text="Запуск вручную", callback_data=f"kumar_os:auto_run:{auto_id}")],
            [InlineKeyboardButton(text="← Сценарии", callback_data="kumar_os:autos")],
            *self._nav(),
        ]
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_buy_pro_confirm(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        bal = int(econ.get("balance", 0))
        after = bal - PRO_PRICE
        enough = bal >= PRO_PRICE
        after_line = (
            f"После покупки     <code>{after:,}</code>"
            if enough else
            f"Не хватает        <code>{PRO_PRICE - bal:,}</code>"
        )
        text = (
            f"<b>ПОДТВЕРЖДЕНИЕ ПОКУПКИ</b>\n"
            f"{HR}\n"
            f"Тариф              <b>KUMAR PRO</b>\n"
            f"Стоимость          <code>{PRO_PRICE:,}</code> напасов\n"
            f"Текущий баланс     <code>{bal:,}</code>\n"
            f"{after_line}\n"
            f"{HR_THIN}\n"
            f"Разовая покупка. Повторно не списывается.\n"
            f"Откроет модули, расширенный ИИ,\n"
            f"автоматизации и расширенную статистику.\n"
            f"{HR}"
        )
        rows: list[list[InlineKeyboardButton]] = []
        if enough:
            _, kb = self.confirmation(user.id,"buy_pro_yes","Купить PRO?","plan")
            return text,kb
        else:
            rows.append([InlineKeyboardButton(
                text="Недостаточно напасов",
                callback_data="kumar_os:plan",
            )])
        rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:plan")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_ultra_info(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        text = (
            f"<b>ULTRA</b>\n"
            f"{HR}\n"
            f"Эксклюзивный уровень доступа.\n\n"
            f"Не продаётся через магазин.\n"
            f"Не имеет автоматической покупки.\n\n"
            f"Для получения обращайтесь к @mcvixer."
        )
        rows = [
            [InlineKeyboardButton(text="← Тариф", callback_data="kumar_os:plan")],
            *self._nav(),
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)


    # ------------------------------------------------------------------
    # Admin Control Center
    # ------------------------------------------------------------------

    def render_admin_home(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id)
        role = resolve_os_role(user.id, econ, self.app)
        if role not in (ROLE_OWNER, ROLE_ADMIN) and not is_system_owner(user.id):
            return self.render_main(user)
        ov = system_overview(self.app) if self._has_perm(user.id,"analytics_view") else None
        if ov is None:
            rows = []
            for perm,title,route in (("users_view","Пользователи","adm_users:0"),
                                     ("audit_view","Журнал","adm_audit:0"),
                                     ("notifications_send","Рассылка","adm_notify")):
                if self._has_perm(user.id,perm):
                    rows.append([button(title,route)])
            return panel("ADMIN CONTROL CENTER",["Доступны разделы по выданным правам. Для смены тарифа по ID используй /osadmin."],rows)
        text = (
            f"<b>KUMAR OS</b>\n"
            f"<code>ADMIN CONTROL CENTER</code>\n"
            f"{HR}\n"
            f"<b>SYSTEM OVERVIEW</b>\n"
            f"Пользователи       <code>{ov['users_total']}</code>\n"
            f"Активны 24ч        <code>{ov['users_active_24h']}</code>\n"
            f"FREE / PRO / ULTRA <code>{ov['plan_free']}</code> / <code>{ov['plan_pro']}</code> / <code>{ov['plan_ultra']}</code>\n"
            f"ADMIN / OWNER      <code>{ov['admins']}</code> / <code>{ov['owners']}</code>\n"
            f"Аккаунты TG        <code>{ov['accounts_connected']}</code>\n"
            f"Модули ON (сумма)  <code>{ov['modules_on_total']}</code>\n"
            f"Автоматизации      <code>{ov['automations_total']}</code>\n"
            f"Аудит записей      <code>{ov['audit_events']}</code>\n"
            f"{HR}"
        )
        rows = []
        if self._has_perm(user.id, "users_view"):
            rows.append([InlineKeyboardButton(text="👥 Пользователи", callback_data="kumar_os:adm_users:0")])
            rows.append([InlineKeyboardButton(text="💎 Тарифы", callback_data="kumar_os:adm_plans")])
        if self._has_perm(user.id, "admin_manage"):
            rows.append([InlineKeyboardButton(text="🛡 Администраторы", callback_data="kumar_os:adm_staff")])
        if self._has_perm(user.id, "analytics_view"):
            rows.append([InlineKeyboardButton(text="📈 Аналитика системы", callback_data="kumar_os:adm_analytics")])
        if self._has_perm(user.id, "system_manage"):
            rows.append([InlineKeyboardButton(text="🩺 Состояние системы", callback_data="kumar_os:adm_health")])
            rows.append([InlineKeyboardButton(text="🚩 Feature flags", callback_data="kumar_os:adm_flags")])
        if self._has_perm(user.id, "notifications_send"):
            rows.append([InlineKeyboardButton(text="📣 Рассылки", callback_data="kumar_os:adm_notify")])
        if self._has_perm(user.id, "audit_view"):
            rows.append([InlineKeyboardButton(text="📜 Журнал действий", callback_data="kumar_os:adm_audit:0")])
        rows.append([InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_users(self, user: types.User, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
        query = self._admin_user_query.get(user.id, "")
        plan_filter = self._admin_user_plan_filter.get(user.id, "")
        data = list_users(self.app, page=page, page_size=10, query=query, plan_filter=plan_filter, **self._user_filters.get(user.id,{}))
        lines = [
            f"<b>УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ</b>",
            f"стр. {data['page']+1}/{data['pages']} · найдено {data['total']}",
            f"Поиск: <code>{html.escape(query or 'не задан')}</code>",
            f"Тариф: <code>{html.escape(plan_filter.upper() or 'все')}</code>",
            HR,
        ]
        rows: list[list[InlineKeyboardButton]] = []
        for u in data["users"]:
            lines.append(
                f"<code>{u['id']}</code> {html.escape(u['name'][:18])}\n"
                f"  {_plan_tag(u['plan'])} · {u['role']} · 🚬{u['balance']:,}"
            )
            rows.append([InlineKeyboardButton(
                text=f"→ {u['id']} {u['name'][:14]}",
                callback_data=f"kumar_os:adm_user:{u['id']}",
            )])
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="«", callback_data=f"kumar_os:adm_users:{page-1}"))
        if page + 1 < data["pages"]:
            nav.append(InlineKeyboardButton(text="»", callback_data=f"kumar_os:adm_users:{page+1}"))
        if nav:
            rows.append(nav)
        rows.append([button(n,"adm_sort:"+k) for n,k in (("Активность","activity"),("Баланс","balance"),("Тариф","plan"),("Модули","modules"))])
        rows.append([button(n,"adm_select:"+k) for n,k in (("Все","all"),("ADMIN","admin"),("USER","user"),("Сессия","connected"),("За сутки","active"))])
        search_row = [InlineKeyboardButton(text="🔎 Поиск по ID/имени", callback_data="kumar_os:adm_search")]
        if query:
            search_row.append(InlineKeyboardButton(text="Сбросить", callback_data="kumar_os:adm_search_clear"))
        rows.append(search_row)
        rows.append([
            InlineKeyboardButton(text="Все", callback_data="kumar_os:adm_filter:all"),
            InlineKeyboardButton(text="FREE", callback_data="kumar_os:adm_filter:free"),
            InlineKeyboardButton(text="PRO", callback_data="kumar_os:adm_filter:pro"),
            InlineKeyboardButton(text="ULTRA", callback_data="kumar_os:adm_filter:ultra"),
        ])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_user(self, user: types.User, target_id: int) -> tuple[str, InlineKeyboardMarkup]:
        card = user_card(self.app, target_id)
        last = card["last_active_ts"]
        last_s = time.strftime("%d.%m.%Y %H:%M", time.localtime(last)) if last else "нет данных"
        text = (
            f"<b>USER PROFILE</b>\n"
            f"{HR}\n"
            f"ID       <code>{card['id']}</code>\n"
            f"Имя      <b>{html.escape(card['name'] or '—')}</b>\n"
            f"Роль     <code>{card['role']}</code>\n"
            f"Тариф    {_plan_tag(card['plan'])}\n"
            f"Баланс   <code>{card['balance']:,}</code>\n"
            f"Активность <code>{last_s}</code>\n"
            f"{HR_THIN}\n"
            f"Модули ON     <code>{sum(1 for m in card['modules'] if m.get('enabled'))}</code>\n"
            f"Автоматизации <code>{card['automations']['total']}</code> "
            f"(on {card['automations']['active']})\n"
            f"Аккаунт TG    <code>{'YES' if card['account'].get('connected') else 'NO'}</code>\n"
            f"{HR}"
        )
        rows = []
        if self._has_perm(user.id, "users_manage"):
            if not card["is_owner"]:
                for key,label in (("max_modules_on","Модули"),("max_automations","Сценарии")):
                    limits = profile_limits(self._econ(target_id))
                    rows.append([button(f"{label} · лимит {limits[key]}",f"adm_cap:{target_id}:{key}")])
            note = str(card.get("admin_notes") or "").strip()
            text += "\n<b>ЗАМЕТКА АДМИНИСТРАЦИИ</b>\n" + (html.escape(note[:400]) if note else "нет заметки") + "\n"
            rows.append([InlineKeyboardButton(text="✏️ Изменить заметку", callback_data=f"kumar_os:adm_note:{target_id}")])
        text += "\nUsername · " + html.escape(card.get("username") or "Нет данных")
        if self._has_perm(user.id,"audit_view"):
            rows.append([button("Журнал пользователя", f"adm_log:{target_id}")])
        if self._has_perm(user.id,"modules_manage") and not card["is_owner"]:
            for mod in card["modules"]:
                if mod["toggleable"]:
                    rows.append([button(("Выключить " if mod["enabled"] else "Включить ")+mod["title"],
                                        f"adm_mod:{target_id}:{mod['id']}:{int(not mod['enabled'])}")])
        if card.get("role") == ROLE_ADMIN and is_system_owner(user.id):
            perms = card.get("admin_perms") or {}
            text += "\n<b>ПРАВА АДМИНИСТРАТОРА</b>\n"
            perm_labels = {
                "users_view":"Просмотр пользователей", "users_manage":"Управление пользователями",
                "plans_manage":"Управление тарифами", "modules_manage":"Управление модулями",
                "automations_view":"Просмотр автоматизаций", "automations_manage":"Управление автоматизациями",
                "notifications_send":"Рассылки", "analytics_view":"Аналитика", "audit_view":"Журнал действий",
                "system_manage":"Настройки системы", "accounts_view":"Просмотр аккаунтов", "admin_manage":"Управление админами",
            }
            for perm in PERMISSIONS:
                if perm in ("admin_manage","system_manage"):
                    continue
                enabled = bool(perms.get(perm, False))
                text += f"{'🟢' if enabled else '⚪'} {html.escape(perm_labels.get(perm, perm))}\n"
                rows.append([InlineKeyboardButton(text=f"{'Отключить' if enabled else 'Разрешить'} · {perm_labels.get(perm, perm)[:22]}", callback_data=f"kumar_os:adm_perm:{target_id}:{perm}:{0 if enabled else 1}")])
        if not card.get("is_owner"):
            if self._has_perm(user.id, "plans_manage"):
                rows.append([
                    InlineKeyboardButton(text="PRO", callback_data=f"kumar_os:adm_plan:{target_id}:pro"),
                    InlineKeyboardButton(text="ULTRA", callback_data=f"kumar_os:adm_plan:{target_id}:ultra"),
                    InlineKeyboardButton(text="FREE", callback_data=f"kumar_os:adm_plan:{target_id}:free"),
                ])
            if is_system_owner(user.id):
                rows.append([
                    InlineKeyboardButton(text="Make ADMIN", callback_data=f"kumar_os:adm_role:{target_id}:admin"),
                    InlineKeyboardButton(text="Make USER", callback_data=f"kumar_os:adm_role:{target_id}:user"),
                ])
        else:
            rows.append([InlineKeyboardButton(text="OWNER — защита", callback_data="kumar_os:admin")])
        rows.append([InlineKeyboardButton(text="← Users", callback_data="kumar_os:adm_users:0")])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_plans(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        ov = system_overview(self.app)
        text = (
            f"<b>PLAN MANAGEMENT</b>\n"
            f"{HR}\n"
            f"FREE   <code>{ov['plan_free']}</code>\n"
            f"PRO    <code>{ov['plan_pro']}</code>\n"
            f"ULTRA  <code>{ov['plan_ultra']}</code>\n"
            f"{HR_THIN}\n"
            f"Выдача через карточку пользователя.\n"
            f"Покупка PRO за напасы — без изменений."
        )
        rows = [
            [InlineKeyboardButton(text="User Management", callback_data="kumar_os:adm_users:0")],
            [InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")],
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_staff(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        staff = list_admins(self.app)[:40]
        lines = [f"<b>ADMIN MANAGEMENT</b>", HR]
        for s in staff:
            lines.append(f"<code>{s['id']}</code> {html.escape(s['name'][:16])} · <b>{s['role']}</b>")
        rows = [[button("Настроить · "+str(u["id"]),f"adm_user:{u['id']}")] for u in staff if u["role"]=="admin"]
        rows.append([button("← Admin","admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_audit(self, user: types.User, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
        entries = list_audit(self.app, limit=11, offset=page * 10, **self._audit_filters.get(user.id,{}))
        lines = [f"<b>AUDIT LOG</b>  p.{page+1}", HR]
        if not entries:
            lines.append("<code>пусто</code>")
        for e in entries[:10]:
            ts = float(e.get("ts") or 0)
            tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
            lines.append(
                f"<code>{tstr}</code> {e.get('actor_id')} → {e.get('target_id') or '—'}\n"
                f"  {html.escape(str(e.get('action')))} {html.escape(str(e.get('old'))[:60])}→{html.escape(str(e.get('new'))[:60])} · {html.escape(e.get('reason','')[:60])} · {html.escape(e.get('result','ok'))}"
            )
        rows = []
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="«", callback_data=f"kumar_os:adm_audit:{page-1}"))
        if len(entries)>10:
            nav.append(InlineKeyboardButton(text="»", callback_data=f"kumar_os:adm_audit:{page+1}"))
        if nav:
            rows.append(nav)
        rows.append([button(n,"adm_audit_filter:"+k) for n,k in (("Админ","actor_id"),("Игрок","target_id"),("Тип","action_prefix"),("Дата","on_date"))])
        if self._audit_filters.get(user.id):
            rows.append([button("Сбросить фильтры","adm_audit_filter:reset")])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


    def render_admin_analytics(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        a = analytics_snapshot(self.app)
        mods = a.get("modules_enabled_counts") or {}
        top = sorted(mods.items(), key=lambda x: -x[1])[:5]
        top_s = ", ".join(f"{k}:{v}" for k, v in top) or "—"
        text = (
            f"<b>ANALYTICS</b>\n"
            f"{HR}\n"
            f"Регистрации с момента обновления · 1д / 7д / 30д\n"
            f"<code>{a['new_users_1d']}</code> / <code>{a['new_users_7d']}</code> / <code>{a['new_users_30d']}</code>\n"
            f"Актив 1д / 7д\n"
            f"<code>{a['active_1d']}</code> / <code>{a['active_7d']}</code>\n"
            f"PRO покупки 30д   <code>{a['pro_purchases_30d']}</code>\n"
            f"ULTRA выдачи 30д  <code>{a['ultra_grants_30d']}</code>\n"
            f"{HR_THIN}\n"
            f"Модули ON (топ): {html.escape(top_s)}"
        )
        rows = [[InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")]]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_health(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        h = system_health(self.app)
        models = ", ".join(html.escape(m) for m in (h.get("ai_text_models") or [])[:4]) or "—"
        text = (
            f"<b>SYSTEM HEALTH</b>\n"
            f"{HR}\n"
            f"OS · {h['os_version']} · Бот · {html.escape(str(getattr(self.app,'BOT_VERSION','нет данных')))}\n"
            f"Сохранение · {date(getattr(self.app,'LAST_SAVE_TS',0))}\n"
            f"Последняя ошибка записи · {date(getattr(self.app,'LAST_SAVE_ERROR_TS',0))}\n"
            f"Users memory   <code>{h.get('users_in_memory')}</code>\n"
            f"AI last        <code>{html.escape(str(h.get('ai_last_working') or '—'))}</code>\n"
            f"AI models      <code>{models}</code>\n"
            f"Telethon sess  <code>{h.get('telethon_sessions')}</code>\n"
            f"Audit size     <code>{h.get('audit_size')}</code>\n"
            f"{HR_THIN}\n"
            f"Flags: {html.escape(str(h.get('feature_flags')))}"
        )
        rows = [[InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")]]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_flags(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        if not is_system_owner(user.id):
            return self.render_admin_home(user)
        flags = get_feature_flags(self.app)
        lines = [f"<b>FEATURE FLAGS</b>", HR]
        rows: list[list[InlineKeyboardButton]] = []
        for k, v in flags.items():
            lines.append(f"<code>{'ON' if v else 'OFF'}</code>  {html.escape(k)}")
            rows.append([InlineKeyboardButton(
                text=f"{'OFF' if v else 'ON'} · {k}",
                callback_data=f"kumar_os:adm_flag:{k}:{0 if v else 1}",
            )])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_notify(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        text = (
            f"<b>NOTIFICATION CENTER</b>\n"
            f"{HR}\n"
            f"Рассылка сегменту пользователей.\n"
            f"Перед отправкой будет показан предпросмотр и отдельная кнопка подтверждения.\n\n"
            f"Сегменты: all · free · pro · ultra · admin"
        )
        rows = [
            [InlineKeyboardButton(text="Broadcast ALL", callback_data="kumar_os:adm_bc:all")],
            [InlineKeyboardButton(text="Broadcast PRO", callback_data="kumar_os:adm_bc:pro")],
            [InlineKeyboardButton(text="Broadcast ULTRA", callback_data="kumar_os:adm_bc:ultra")],
            [InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")],
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    async def cmd_kumar_os(self, message: types.Message):
        user = message.from_user
        if not user:
            return
        if message.chat.type != "private":
            await message.answer("Открой /kumaros в личном чате с ботом.")
            return
        text, kb = self.render_main(user)
        await self._save("os_open")
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

    async def cmd_os_identity(self,message):
        user=message.from_user
        if user and message.chat.type=="private":
            econ=self._econ(user.id,user.first_name)
            await message.answer(f"Telegram ID · {user.id}\nАккаунт · @{user.username or '—'}\nРоль · {resolve_os_role(user.id,econ,self.app).upper()}\nТариф · {PLAN_LABELS[get_plan(econ,user.id)]}")
            await self._save("os_identity")

    def _resolve_target_id(self, message: types.Message) -> int | None:
        if message.reply_to_message and message.reply_to_message.from_user:
            return message.reply_to_message.from_user.id
        parts = (message.text or "").split()
        for tok in parts[1:]:
            t = tok.strip().lstrip("-")
            if t.isdigit():
                return int(tok.strip())
        return None

    async def cmd_grant_ultra(self, message: types.Message):
        """Shortcut: /grantultra → osadmin ultra <id>"""
        if not message.from_user or not self._has_perm(message.from_user.id, "plans_manage"):
            await message.reply("Недостаточно прав: требуется plans_manage.")
            return
        target_id = self._resolve_target_id(message)
        if not target_id:
            await message.reply("Использование: /grantultra <user_id> или ответом.")
            return
        await self._admin_apply(message, target_id, PLAN_ULTRA)

    async def cmd_os_admin(self, message: types.Message):
        """Admin OS control.

        /osadmin status <user_id>
        /osadmin pro <user_id>
        /osadmin ultra <user_id>
        /osadmin free <user_id>
        /osadmin log <user_id>
        Also accepts reply-to instead of user_id.
        """
        user = message.from_user
        if message.chat.type != "private":
            await message.reply("Открой команду в личном чате.")
            return
        if not user or not self._has_perm(user.id, "plans_manage"):
            await message.reply("Недостаточно прав: требуется plans_manage.")
            return

        parts = (message.text or "").split()
        if len(parts) < 2:
            await message.reply(
                "<b>OS ADMIN</b>\n"
                "<code>/osadmin status [id]</code>\n"
                "<code>/osadmin pro [id]</code>\n"
                "<code>/osadmin ultra [id]</code>\n"
                "<code>/osadmin free [id]</code>\n"
                "<code>/osadmin log [id]</code>\n"
                "id можно заменить ответом на сообщение.",
                parse_mode="HTML",
            )
            return

        action = parts[1].lower().strip()
        target_id = self._resolve_target_id(message)
        if target_id is None and len(parts) >= 3 and parts[2].lstrip("-").isdigit():
            target_id = int(parts[2])
        if target_id is None:
            await message.reply("Укажи user_id или ответь на сообщение.")
            return

        if action in ("status","check","info","log","history","purchases") and not self._has_perm(user.id,"users_view"):
            await message.reply("Недостаточно прав.")
            return
        if action in ("status", "check", "info"):
            econ = self._econ(target_id)
            plan = get_plan(econ)
            bal = int(econ.get("balance") or 0)
            log = get_purchase_log(econ, limit=5)
            lines = [
                f"<b>OS STATUS</b>  <code>{target_id}</code>",
                f"Тариф   <code>{_plan_tag(plan)}</code>",
                f"Баланс  <code>{bal:,}</code>",
            ]
            if log:
                lines.append("Последние события:")
                for e in reversed(log):
                    lines.append(
                        f"<code>{e.get('event')}</code> "
                        f"{e.get('from', '')}->{e.get('to', e.get('price', ''))}"
                    )
            await message.reply("\n".join(lines), parse_mode="HTML")
            return

        if action in ("log", "history", "purchases"):
            econ = self._econ(target_id)
            log = get_purchase_log(econ, limit=15)
            if not log:
                await message.reply(f"История покупок <code>{target_id}</code> пуста.", parse_mode="HTML")
                return
            lines = [f"<b>OS LOG</b>  <code>{target_id}</code>"]
            for e in reversed(log):
                ts = float(e.get("ts") or 0)
                tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
                lines.append(
                    f"<code>{tstr}</code> {html.escape(str(e.get('event')))} "
                    f"{e.get('from', '')}->{e.get('to', '')} "
                    f"{('price=' + str(e['price'])) if 'price' in e else ''}"
                )
            await message.reply("\n".join(lines), parse_mode="HTML")
            return

        plan_map = {
            "pro": PLAN_PRO,
            "ultra": PLAN_ULTRA,
            "free": PLAN_FREE,
            "revoke": PLAN_FREE,
            "remove": PLAN_FREE,
        }
        if action not in plan_map:
            await message.reply("Неизвестное действие. status | pro | ultra | free | log")
            return

        await self._admin_apply(message, target_id, plan_map[action])

    async def _admin_apply(self, message: types.Message, target_id: int, plan: str):
        if message.chat.type != "private":
            await message.reply("Управление доступно в личном чате.")
            return
        actor = message.from_user.id
        t, kb = self.confirmation(actor, f"adm_plan:{target_id}:{plan}",
                                  f"Установить {plan.upper()} пользователю {target_id}?", "admin")
        await message.answer(t, reply_markup=kb, parse_mode="HTML")

    async def _process_automation_message(self, message):
        user = message.from_user
        body = (message.text or "").strip()
        if not user or not body or body.startswith("/") or unavailable(self.app,user.id,"auto_run"):
            return
        econ = self._econ(user.id)
        if not check_module(econ,"autopilot"):
            return
        for auto in list(econ["os_automations"]):
            if auto.get("enabled") and matches(auto, body, message.chat.id, getattr(message.chat,"username",None)):
                try:
                    await execute(self.app, user.id, auto["id"], body, f"{message.chat.id}:{message.message_id}")
                except ValueError:
                    continue

    async def on_auto_text(self, message: types.Message):
        self._purge_stale_pending()
        user = message.from_user
        if not user:
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler
        if user.id not in self._pending_auto:
            await self._process_automation_message(message)
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler
        if message.chat.type != "private":
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler

        state = self._pending_auto[user.id]
        step = state.get("step")
        gate = "adm_user" if step == "plan_reason" or step.startswith(("admin","broadcast")) else "auto_new"
        if unavailable(self.app, user.id, gate):
            self._pending_auto.pop(user.id, None)
            await message.reply("Раздел временно отключён.")
            return
        text = (message.text or "").strip()
        if not text:
            return
        if text.lower() in ("/cancel", "отмена", "cancel"):
            self._pending_auto.pop(user.id, None)
            await message.reply("Отменено.")
            return

        if step == "admin_note":
            target_id = int(state.get("target_id") or 0)
            self._pending_auto.pop(user.id, None)
            if not self._has_perm(user.id, "users_manage"):
                await message.reply("Нет права users_manage.")
                return
            try:
                set_admin_note(self.app, user.id, target_id, text[:500])
                await self._save("os_admin_note")
                await message.reply("Заметка сохранена.")
                profile_text, profile_kb = self.render_admin_user(user, target_id) if self._has_perm(user.id,"users_view") else self.render_admin_home(user)
                await message.answer(profile_text, reply_markup=profile_kb, parse_mode="HTML")
            except Exception as exc:
                await message.reply("Не удалось сохранить заметку: " + html.escape(str(exc)[:180]))
            return

        if step == "admin_user_search":
            if not self._has_perm(user.id, "users_view"):
                self._pending_auto.pop(user.id, None)
                await message.reply("Поиск отменён: нет права users_view.")
                return
            self._pending_auto.pop(user.id, None)
            self._admin_user_query[user.id] = text[:80]
            body, kb = self.render_admin_users(user, 0)
            await message.answer(body, reply_markup=kb, parse_mode="HTML")
            return

        if step == "broadcast_text":
            if not self._has_perm(user.id, "notifications_send"):
                self._pending_auto.pop(user.id, None)
                await message.reply("Рассылка отменена: право notifications_send больше недоступно.")
                return
            if len(text) > 1000:
                await message.reply("Сократи объявление до 1000 символов.")
                return
            state["body"] = text
            state["recipients"] = target_ids_for_segment(self.app, state["segment"])
            state["step"] = "broadcast_confirm"
            _, confirmation_kb = self.confirmation(user.id,"adm_bc_confirm","Отправить рассылку?","admin")
            state["_ts"] = time.time()
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ Подтвердить отправку", callback_data="kumar_os:adm_bc_confirm")],
                [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:adm_bc_cancel")],
            ])
            await message.answer(
                f"<b>ПРЕДПРОСМОТР РАССЫЛКИ</b>\n{HR}\n"
                f"Сегмент: <code>{html.escape(str(state.get('segment') or 'all'))}</code>\n"
                f"Получателей: {len(state['recipients'])}\n\n"
                f"{html.escape(state['body'])}\n\n"
                f"Нажми подтверждение, чтобы отправить. Текст не будет отправлен до подтверждения.",
                reply_markup=confirmation_kb, parse_mode="HTML",
            )
            return

        if step == "broadcast_confirm":
            await message.reply("Рассылка ожидает подтверждения кнопкой под предпросмотром. Для отмены нажми «Отмена» или отправь /cancel.")
            return

        if step == "admin_cap":
            if not self._has_perm(user.id,"users_manage") or not text.isdecimal() or len(text)>3:
                await message.reply("Введи целое число в пределах тарифа или /cancel.")
                return
            self._pending_auto.pop(user.id,None)
            t,k = self.confirmation(user.id,f"adm_cap_set:{state['target']}:{state['key']}:{text}",
                f"Пользователь {state['target']}. Установить лимит {state['key']} равным {text}?","admin")
            await message.answer(t,reply_markup=k,parse_mode="HTML")
            return
        if step == "admin_audit_filter":
            if not self._has_perm(user.id,"audit_view"):
                self._pending_auto.pop(user.id,None)
                return
            from datetime import date as calendar_date
            key=state["key"]
            try:
                if key in ("actor_id","target_id"):
                    value=int(text)
                elif key=="on_date":
                    value=calendar_date.fromisoformat(text).isoformat()
                else:
                    value=text[:40]
            except ValueError:
                await message.reply("Неверный формат. Попробуй ещё раз или /cancel.")
                return
            self._audit_filters.setdefault(user.id,{})[key]=value
            self._pending_auto.pop(user.id,None)
            t,k=self.render_admin_audit(user)
            await message.answer(t,reply_markup=k,parse_mode="HTML")
            return
        if step == "plan_reason":
            args = state["args"]
            self._pending_auto.pop(user.id,None)
            if not self._has_perm(user.id,"plans_manage"):
                await message.answer("Нет права менять тариф.")
                return
            self._plan_reasons[user.id] = text[:120]
            t,k = self.confirmation(user.id,args,f"Изменить тариф пользователя {args.split(':')[1]} на {args.split(':')[2].upper()}? Причина: {text[:120]}", "admin")
            await message.answer(t,reply_markup=k,parse_mode="HTML")
            return
        if step == "rename":
            ok, result = update_automation(self._econ(user.id), state["id"], name=text[:40])
            self._pending_auto.pop(user.id,None)
            await self._save("os_rename")
            await message.reply("Название обновлено." if ok else result)
            return
        if step == "name":
            state["name"] = text[:40]
            state["step"] = "trigger_type"
            rows=[[button(label,"aw_trig:"+k)] for k,label in TRIGGERS.items()]
            rows.append([button("Отмена","autos")])
            await message.answer("Когда запускать сценарий?",reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
            return

        if step == "trigger_value":
            state["trigger_value"] = text[:120]
            state["step"] = "condition_type"
            await self._send_condition_picker(message)
            return

        if step == "condition_value":
            state["condition_value"] = text[:120]
            state["step"] = "action_type"
            await self._send_action_picker(message)
            return

        if step == "action_value":
            state["action_value"] = text[:120]
            await self._finish_auto_wizard(message, user)
            return

    async def _send_condition_picker(self, message: types.Message):
        rows = []
        for cid, label in CONDITIONS.items():
            rows.append([InlineKeyboardButton(
                text=label,
                callback_data=f"kumar_os:aw_cond:{cid}",
            )])
        rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
        await message.answer(
            f"<b>УСЛОВИЕ</b>\n{HR}\nВыбери условие:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML",
        )

    async def _send_action_picker(self, message: types.Message):
        rows = []
        for aid, label in ACTIONS.items():
            rows.append([InlineKeyboardButton(
                text=label,
                callback_data=f"kumar_os:aw_act:{aid}",
            )])
        rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
        await message.answer(
            f"<b>ДЕЙСТВИЕ</b>\n{HR}\nВыбери действие:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML",
        )

    async def _finish_auto_wizard(self, message: types.Message, user: types.User):
        state = self._pending_auto.get(user.id) or {}
        state["step"] = "preview"
        labels = [state.get("name", ""), TRIGGERS[state["trigger_type"]], state.get("trigger_value",""),
                  CONDITIONS[state["condition_type"]], state.get("condition_value",""),
                  ACTIONS[state["action_type"]], state.get("action_value","")]
        t,k = self.confirmation(user.id,"aw_create", " → ".join(v for v in labels if v), "autos")
        await message.answer(t,reply_markup=k,parse_mode="HTML")

    async def _create_scenario(self, message, user):
        state = self._pending_auto.pop(user.id, {}) or {}
        if state.get("step") != "preview":
            raise ValueError("Сценарий устарел.")
        econ = self._econ(user.id, user.first_name)
        ok, msg = add_automation(
            econ,
            state.get("name", "Сценарий"),
            edit_id=state.get("edit_id"),
            trigger_type=state.get("trigger_type", "manual"),
            trigger_value=state.get("trigger_value", ""),
            condition_type=state.get("condition_type", "always"),
            condition_value=state.get("condition_value", ""),
            action_type=state.get("action_type", "notify"),
            action_value=state.get("action_value", ""),
        )
        await self._save("os_automation")
        await message.reply("Сценарий сохранён." if ok else f"Ошибка: {msg}")
        t, kb = self.render_autos(user)
        await message.answer(t, reply_markup=kb, parse_mode="HTML")

    async def callback_handler(self, callback: types.CallbackQuery):
        self._purge_stale_pending()
        user = callback.from_user
        if not user:
            await callback.answer()
            return

        data = callback.data or ""
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else "main"
        msg = callback.message

        if not msg or msg.chat.type != "private" or msg.chat.id != user.id:
            await callback.answer("Открой /kumaros в личном чате.", show_alert=True)
            return
        now = time.monotonic()
        start,count = self._clicks.get(user.id,(now,0))
        if now-start>5:
            start,count=now,0
        if count>=35:
            await callback.answer("Слишком много нажатий. Подожди несколько секунд.")
            return
        if len(self._clicks)>4096:
            self._clicks={k:v for k,v in self._clicks.items() if now-v[0]<5}
        self._clicks[user.id]=(start,count+1)
        try:
            confirmed = action == "confirm"
            if confirmed:
                parts = ["kumar_os", *self.take_confirmation(user.id, parts[-1]).split(":")]
                action = parts[1]
            if action == "cancel_confirm":
                self._confirmations.pop(user.id,None)
                self._pending_auto.pop(user.id,None)
                action = parts[2] if len(parts)>2 and parts[2] in ("admin","autos","backup","memory","plan") else "main"
            blocked = unavailable(self.app,user.id,action)
            if blocked:
                await callback.answer(blocked,show_alert=True)
                return
            if action == "adm_plan" and not confirmed:
                if not self._has_perm(user.id,"plans_manage"):
                    raise ValueError("Нет права менять тариф.")
                self._pending_auto[user.id] = {"step":"plan_reason","args":":".join(parts[1:]),"_ts":time.time()}
                await msg.answer("Укажи причину изменения тарифа. Для отмены отправь /cancel.")
                await callback.answer()
                return
            critical = {"adm_role":("Изменить роль","admin"),"adm_perm":("Изменить право","admin"),
                        "adm_mod":("Изменить модуль пользователя","admin"),"adm_flag":("Изменить системную настройку","admin"),
                        "auto_del":("Удалить сценарий","autos"),"backup_restore":("Восстановить настройки из копии","backup"),
                        "memory_clear":("Удалить сохранённые факты личного чата","memory")}
            if action in critical and not confirmed:
                if action.startswith("adm_") and not (is_system_owner(user.id) or action == "adm_mod" and self._has_perm(user.id,"modules_manage")):
                    raise ValueError("Недостаточно прав.")
                title,back = critical[action]
                t,k = self.confirmation(user.id,":".join(parts[1:]),title+"? "+" · ".join(parts[2:]),back)
                await self._edit(msg,t,k)
                await callback.answer()
                return
            if action in ("backup","backup_make","backup_restore","backup_check","inbox","readall","read","erase",
                          "quick","pin","categories","mute","memory","memory_clear","updates","support","card","tool"):
                t,k = self.personal_panel(user,parts)
                if action in ("backup_make","backup_restore","readall","read","erase","mute","pin","memory_clear"):
                    await self._save("os_preferences")
                await self._edit(msg,t,k)
                await callback.answer()
                return
            if action in ("daily","plan_history"):
                econ = self._econ(user.id)
                if action == "daily":
                    totals = {}
                    for entry in econ["os_metrics"].values():
                        for day,n in entry["days"].items():
                            totals[day] = totals.get(day,0)+n
                    lines = [f"{day} · {totals[day]}" for day in sorted(totals)[-30:]]
                else:
                    lines = [f"{date(e['ts'])} · {escape_plan}" for e in get_purchase_log(econ)
                             if e.get("event") == "plan_set" for escape_plan in [html.escape(str(e.get("to","")).upper())]]
                t,k = panel("Активность по дням" if action=="daily" else "История тарифа", lines or ["Нет данных."],[])
                await self._edit(msg,t,k)
                await callback.answer()
                return
            if action.startswith(("aw_","auto_")) and action not in ("auto_del","auto_log"):
                if not check_module(self._econ(user.id),"autopilot"):
                    raise ValueError("Включи AutoPilot на тарифе PRO или ULTRA.")
            if action == "aw_create":
                if not confirmed:
                    raise ValueError("Подтверди создание сценария.")
                await self._create_scenario(msg,user)
                await callback.answer()
                return
            if action == "auto_rename":
                self._pending_auto[user.id] = {"step":"rename","id":parts[2],"_ts":time.time()}
                await msg.answer("Введи новое название или /cancel.")
                await callback.answer()
                return
            if action == "main":
                text, kb = self.render_main(user)
                await self._edit(msg, text, kb)
                await self._save("os_open")
                await callback.answer()
                return

            if action == "plan":
                text, kb = self.render_plan(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "compare":
                text, kb = self.render_compare(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "modules":
                text, kb = self.render_modules(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "chat_analytics":
                days = int(parts[2]) if len(parts) > 2 and parts[2] in ("1","7","30") else 7
                text, kb = await self.render_chat_analytics(user, days)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "settings":
                text, kb = self.render_settings(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "stats":
                text, kb = self.render_stats(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "history":
                text, kb = self.render_history(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "ai":
                text, kb = self.render_ai_center(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "accounts":
                text, kb = self.render_accounts(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "autos":
                self._pending_auto.pop(user.id,None)
                text, kb = self.render_autos(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "ultra_info":
                text, kb = self.render_ultra_info(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "buy_pro" or action == "buy_pro_yes" and not confirmed:
                econ = self._econ(user.id)
                if get_plan(econ, user.id) != PLAN_FREE:
                    await callback.answer("Уже активен PRO или выше.", show_alert=True)
                    return
                text, kb = self.render_buy_pro_confirm(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "buy_pro_yes":
                await self._do_buy_pro(callback)
                return

            if action == "mod" and len(parts) >= 4:
                mid = parts[2]
                enable = parts[3] == "1"
                econ = self._econ(user.id, user.first_name)
                ok, msg_txt = set_module(econ, mid, enable, user_id=user.id)
                if ok:
                    await self._save("os_module_toggle")
                    text, kb = self.render_modules(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("ON" if enable else "OFF")
                else:
                    await callback.answer(msg_txt, show_alert=True)
                return

            if action == "pick" and len(parts)==4 and parts[2] in ("primary_model","backup_model"):
                model = next((m for m in getattr(self.app,"ACTIVE_MODELS",[]) if self._model_key(m)==parts[3]),None)
                if not model:
                    raise ValueError("Список моделей изменился. Открой ИИ-центр.")
                parts[3] = model
                action = "set"
            if action == "set" and len(parts) >= 4:
                key = parts[2]
                raw = ":".join(parts[3:]) if key in ("primary_model", "backup_model") else parts[3]
                econ = self._econ(user.id, user.first_name)
                if key in ("notify_os", "compact_mode", "auto_failover", "memory_enabled"):
                    value: Any = raw == "1"
                elif key in ("ai_style", "primary_model", "backup_model"):
                    value = raw
                else:
                    await callback.answer("Неизвестная настройка", show_alert=True)
                    return
                if key in ("primary_model","backup_model") and value not in getattr(self.app,"ACTIVE_MODELS",[]):
                    raise ValueError("Модель больше не доступна.")
                ok, msg_txt = update_setting(econ, key, value)
                if ok:
                    await self._save("os_setting")
                    # Return to the screen that makes sense
                    if key in ("ai_style", "primary_model", "backup_model", "auto_failover", "memory_enabled"):
                        text, kb = self.render_ai_center(user)
                    else:
                        text, kb = self.render_settings(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("Сохранено")
                else:
                    await callback.answer(msg_txt, show_alert=True)
                return

            if action in ("auto_new","auto_edit"):
                econ = self._econ(user.id)
                if not check_access(econ, "automation_builder"):
                    await callback.answer("Нужен PRO", show_alert=True)
                    return
                if not check_module(econ, "autopilot"):
                    await callback.answer("Сначала включи модуль AutoPilot в каталоге модулей.", show_alert=True)
                    return
                pending={"step":"name","_ts":time.time()}
                if action=="auto_edit":
                    aid=parts[2]
                    if not any(a.get("id")==aid for a in econ["os_automations"]):
                        raise ValueError("Сценарий уже удалён.")
                    pending["edit_id"]=aid
                self._pending_auto[user.id]=pending
                await self._edit(msg, "Как назвать сценарий? Напиши название в чат.",
                                 InlineKeyboardMarkup(inline_keyboard=[[button("Отмена","autos")]]))
                await callback.answer()
                return
            if action == "aw_trig" and len(parts)>=3:
                state=self._pending_auto.get(user.id,{})
                tid=parts[2]
                if state.get("step")!="trigger_type" or tid not in TRIGGERS:
                    raise ValueError("Открой конструктор заново.")
                state["trigger_type"]=tid
                if tid in ("keyword","chat"):
                    state["step"]="trigger_value"
                    await msg.answer("Введи ID или @username чата." if tid=="chat" else "Введи ключевое слово.")
                else:
                    state["step"]="condition_type"
                    await self._send_condition_picker(msg)
                await callback.answer()
                return

            if action in ("aw_cond","aw_act") and self._pending_auto.get(user.id,{}).get("step") != {"aw_cond":"condition_type","aw_act":"action_type"}[action]:
                raise ValueError("Эта кнопка от другого шага. Открой конструктор заново.")
            if action == "aw_cond" and len(parts) >= 3:
                cid = parts[2]
                if user.id not in self._pending_auto:
                    await callback.answer("Сессия конструктора истекла", show_alert=True)
                    return
                if cid not in CONDITIONS:
                    await callback.answer("Неизвестное условие", show_alert=True)
                    return
                state = self._pending_auto[user.id]
                state["condition_type"] = cid
                if cid in ("text_match", "keyword", "chat", "ai_check"):
                    state["step"] = "condition_value"
                    prompt = {
                        "text_match": "Текст для совпадения:",
                        "keyword": "Ключевое слово:",
                        "chat": "ID или название чата:",
                        "ai_check": "Инструкция для ИИ-проверки:",
                    }[cid]
                    await self._edit(
                        msg,
                        f"<b>УСЛОВИЕ</b>\n{HR}\n{html.escape(CONDITIONS[cid])}\n\n{prompt}",
                        InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")],
                        ]),
                    )
                else:
                    state["condition_value"] = ""
                    state["step"] = "action_type"
                    rows = [[InlineKeyboardButton(text=label, callback_data=f"kumar_os:aw_act:{aid}")]
                            for aid, label in ACTIONS.items()]
                    rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
                    await self._edit(
                        msg,
                        f"<b>ДЕЙСТВИЕ</b>\n{HR}\nВыбери действие:",
                        InlineKeyboardMarkup(inline_keyboard=rows),
                    )
                await callback.answer()
                return

            if action == "aw_act" and len(parts) >= 3:
                aid = parts[2]
                if user.id not in self._pending_auto:
                    await callback.answer("Сессия конструктора истекла", show_alert=True)
                    return
                if aid not in ACTIONS:
                    await callback.answer("Неизвестное действие", show_alert=True)
                    return
                state = self._pending_auto[user.id]
                state["action_type"] = aid
                if aid in ("notify", "draft_reply", "reminder", "ai_process"):
                    state["step"] = "action_value"
                    prompt = {
                        "notify": "Текст уведомления (или «.» для шаблона):",
                        "draft_reply": "Черновик ответа / инструкция:",
                        "reminder": "Что напомнить через 10 минут?",
                        "ai_process": "Промпт для ИИ:",
                    }[aid]
                    await self._edit(
                        msg,
                        f"<b>ДЕЙСТВИЕ</b>\n{HR}\n{html.escape(ACTIONS[aid])}\n\n{prompt}",
                        InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")],
                        ]),
                    )
                else:
                    state["action_value"] = ""
                    await self._finish_auto_wizard(msg, user)
                await callback.answer()
                return

            if action == "auto_tog" and len(parts) >= 3:
                aid = parts[2]
                econ = self._econ(user.id)
                autos = econ.get("os_automations") or []
                current = next((a for a in autos if a.get("id") == aid), None)
                if not current:
                    await callback.answer("Не найдено", show_alert=True)
                    return
                ok, _ = toggle_automation(econ, aid, not bool(current.get("enabled")))
                if ok:
                    await self._save("os_auto_toggle")
                    text, kb = self.render_autos(user)
                    await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "auto_del" and len(parts) >= 3:
                aid = parts[2]
                econ = self._econ(user.id)
                ok, _ = delete_automation(econ, aid)
                if ok:
                    await self._save("os_auto_del")
                    text, kb = self.render_autos(user)
                    await self._edit(msg, text, kb)
                await callback.answer("Удалено" if ok else "Не найдено")
                return

            if action == "auto_log" and len(parts) >= 3:
                text, kb = self.render_auto_log(user, parts[2])
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "auto_run" and len(parts) >= 3:
                aid = parts[2]
                econ = self._econ(user.id)
                auto = next((a for a in (econ.get("os_automations") or []) if a.get("id") == aid), None)
                if not check_module(econ, "autopilot"):
                    await callback.answer("Модуль AutoPilot выключен.", show_alert=True)
                    return
                if not auto or not auto.get("enabled"):
                    await callback.answer("Сценарий выключен или не найден", show_alert=True)
                    return
                await execute(self.app,user.id,aid,"Ручной запуск",callback.id)
                text, kb = self.render_auto_log(user, aid)
                await self._edit(msg, text, kb)
                await callback.answer("Зафиксировано")
                return

            # Server-side authorization for every admin screen/action. Hiding a button
            # is not authorization; callback data can be forged by any client.
            admin_permissions = {
                "adm_users": "users_view", "adm_user": "users_view",
                "adm_search": "users_view", "adm_search_clear": "users_view", "adm_filter": "users_view",
                "adm_plans": "users_view", "adm_staff": "admin_manage",
                "adm_audit": "audit_view", "adm_plan": "plans_manage",
                "adm_role": "admin_manage", "adm_perm": "admin_manage", "adm_note": "users_manage", "adm_analytics": "analytics_view",
                "adm_health": "system_manage", "adm_flags": "system_manage",
                "adm_flag": "system_manage", "adm_notify": "notifications_send",
                "adm_bc": "notifications_send", "adm_bc_confirm": "notifications_send",
            }
            required_perm = admin_permissions.get(action)
            if required_perm and not self._has_perm(user.id, required_perm):
                await callback.answer("Недостаточно прав для этого раздела.", show_alert=True)
                return

            if action == "admin":
                if not is_system_owner(user.id) and not any(self._has_perm(user.id, p) for p in PERMISSIONS):
                    await callback.answer("Нет доступа к админ-панели.", show_alert=True)
                    return
                text, kb = self.render_admin_home(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_search":
                self._pending_auto[user.id] = {"step": "admin_user_search", "_ts": time.time()}
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена", callback_data="kumar_os:adm_users:0")]])
                await self._edit(msg, "<b>ПОИСК ПОЛЬЗОВАТЕЛЯ</b>\nОтправь Telegram ID или часть имени.", kb)
                await callback.answer()
                return

            if action == "adm_search_clear":
                self._admin_user_query.pop(user.id, None)
                text, kb = self.render_admin_users(user, 0)
                await self._edit(msg, text, kb)
                await callback.answer("Поиск сброшен")
                return

            if action == "adm_filter":
                value = parts[2] if len(parts) > 2 else "all"
                self._admin_user_plan_filter[user.id] = "" if value == "all" else value
                text, kb = self.render_admin_users(user, 0)
                await self._edit(msg, text, kb)
                await callback.answer("Фильтр обновлён")
                return

            if action in ("adm_cap","adm_cap_set"):
                if not self._has_perm(user.id,"users_manage"):
                    raise ValueError("Недостаточно прав.")
                tid,key=int(parts[2]),parts[3]
                if is_system_owner(tid) or key not in ("max_modules_on","max_automations"):
                    raise ValueError("Лимит защищён.")
                if action=="adm_cap":
                    self._pending_auto[user.id]={"step":"admin_cap","target":tid,"key":key,"_ts":time.time()}
                    await msg.answer("Введи новый лимит, максимум "+str(get_limits(get_plan(self._econ(tid)))[key])+".")
                else:
                    if not confirmed:
                        raise ValueError("Требуется подтверждение.")
                    from kumar_os_admin import change_cap
                    change_cap(self.app,user.id,tid,key,int(parts[4]))
                    await self._save("os_cap")
                    await msg.answer("Лимит сохранён.")
                await callback.answer()
                return
            if action == "adm_audit_filter":
                if not self._has_perm(user.id,"audit_view"):
                    raise ValueError("Нет доступа к журналу.")
                key=parts[2]
                if key=="reset":
                    self._audit_filters.pop(user.id,None)
                    t,k=self.render_admin_audit(user)
                    await self._edit(msg,t,k)
                elif key in ("actor_id","target_id","on_date","action_prefix"):
                    self._pending_auto[user.id]={"step":"admin_audit_filter","key":key,"_ts":time.time()}
                    await msg.answer({"actor_id":"Введи ID администратора.","target_id":"Введи ID пользователя.",
                        "on_date":"Введи дату UTC в формате ГГГГ-ММ-ДД.","action_prefix":"Введи тип из журнала, например plan_set."}[key])
                await callback.answer()
                return
            if action in ("adm_sort","adm_select","adm_log","adm_mod"):
                permission = {"adm_sort":"users_view","adm_select":"users_view","adm_log":"audit_view","adm_mod":"modules_manage"}[action]
                if not self._has_perm(user.id,permission):
                    raise ValueError("Недостаточно прав.")
                if action in ("adm_sort","adm_select"):
                    filters = self._user_filters.setdefault(user.id,{})
                    filters["sort" if action=="adm_sort" else "selection"] = parts[2]
                    t,k = self.render_admin_users(user,0)
                elif action == "adm_log":
                    entries = list_audit(self.app, target_id=int(parts[2]),limit=12)
                    lines = [f"{date(e['ts'])} · {e['actor_id']} · {html.escape(e['action'])} · {html.escape(e.get('reason',''))}" for e in entries]
                    t,k = panel("Журнал пользователя", lines or ["Нет событий."], [[button("Админ-панель","admin")]])
                else:
                    admin_toggle_module(self.app,user.id,int(parts[2]),parts[3],parts[4]=="1")
                    await self._save("os_admin_module")
                    t,k = self.render_admin_home(user)
                await self._edit(msg,t,k)
                await callback.answer()
                return
            if action == "adm_users":
                if self._pending_auto.get(user.id, {}).get("step") == "admin_user_search":
                    self._pending_auto.pop(user.id, None)
                page = int(parts[2]) if len(parts) > 2 and str(parts[2]).isdigit() else 0
                text, kb = self.render_admin_users(user, page)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_user" and len(parts) >= 3:
                if self._pending_auto.get(user.id, {}).get("step") == "admin_note":
                    self._pending_auto.pop(user.id, None)
                tid = int(parts[2])
                text, kb = self.render_admin_user(user, tid) if self._has_perm(user.id,"users_view") else self.render_admin_home(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_plans":
                text, kb = self.render_admin_plans(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_staff":
                text, kb = self.render_admin_staff(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_audit":
                page = int(parts[2]) if len(parts) > 2 and str(parts[2]).isdigit() else 0
                text, kb = self.render_admin_audit(user, page)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_plan" and len(parts) >= 4:
                if not self._is_admin(user.id):
                    await callback.answer("Нет прав", show_alert=True)
                    return
                tid = int(parts[2])
                plan = parts[3]
                try:
                    msg_txt = await admin_change_plan(self.app, user.id, tid, plan,self._plan_reasons.pop(user.id,"Команда администратора"))
                    await self._save("os_admin_plan")
                    text, kb = self.render_admin_user(user, tid) if self._has_perm(user.id,"users_view") else self.render_admin_home(user)
                    await self._edit(msg, text, kb)
                    await callback.answer(msg_txt)
                    try:
                        await self.app.notify_user(tid, f"<b>KUMAR OS</b>\nТариф: <b>{plan.upper()}</b>", parse_mode="HTML")
                    except Exception:
                        pass
                except Exception as exc:
                    await callback.answer(str(exc)[:180], show_alert=True)
                return

            if action == "adm_role" and len(parts) >= 4:
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                tid = int(parts[2])
                role = parts[3]
                try:
                    msg_txt = await admin_set_role(self.app, user.id, tid, role)
                    await self._save("os_admin_role")
                    text, kb = self.render_admin_user(user, tid) if self._has_perm(user.id,"users_view") else self.render_admin_home(user)
                    await self._edit(msg, text, kb)
                    await callback.answer(msg_txt)
                except Exception as exc:
                    await callback.answer(str(exc)[:180], show_alert=True)
                return

            if action == "adm_note" and len(parts) >= 3:
                tid = int(parts[2])
                self._pending_auto[user.id] = {"step": "admin_note", "target_id": tid, "_ts": time.time()}
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена", callback_data=f"kumar_os:adm_user:{tid}")]])
                await self._edit(msg, f"<b>ЗАМЕТКА ДЛЯ {tid}</b>\nОтправь текст заметки (до 500 символов).", kb)
                await callback.answer()
                return

            if action == "adm_perm" and len(parts) >= 5:
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                tid = int(parts[2])
                perm = parts[3]
                enabled = parts[4] == "1"
                try:
                    admin_update_permissions(self.app, user.id, tid, {perm: enabled})
                    await self._save("os_admin_permission")
                    text, kb = self.render_admin_user(user, tid) if self._has_perm(user.id,"users_view") else self.render_admin_home(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("Право обновлено")
                except Exception as exc:
                    await callback.answer(str(exc)[:160], show_alert=True)
                return

            if action == "adm_analytics":
                text, kb = self.render_admin_analytics(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_health":
                text, kb = self.render_admin_health(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_flags":
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                text, kb = self.render_admin_flags(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_flag" and len(parts) >= 4:
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                key, val = parts[2], parts[3] == "1"
                try:
                    set_feature_flag(self.app, user.id, key, val)
                    await self._save("os_flag")
                    text, kb = self.render_admin_flags(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("OK")
                except Exception as exc:
                    await callback.answer(str(exc)[:160], show_alert=True)
                return

            if action == "adm_notify":
                self._pending_auto.pop(user.id,None)
                text, kb = self.render_admin_notify(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_bc_cancel":
                self._pending_auto.pop(user.id, None)
                await callback.answer("Рассылка отменена")
                try:
                    await msg.edit_text("Рассылка отменена.", reply_markup=None)
                except Exception:
                    pass
                return

            if action == "adm_bc_confirm":
                if not confirmed:
                    raise ValueError("Открой новый предпросмотр.")
                state = self._pending_auto.get(user.id) or {}
                if state.get("step") != "broadcast_confirm" or not state.get("body"):
                    await callback.answer("Предпросмотр устарел. Создай рассылку заново.", show_alert=True)
                    return
                if not self._has_perm(user.id, "notifications_send"):
                    self._pending_auto.pop(user.id, None)
                    await callback.answer("Недостаточно прав", show_alert=True)
                    return
                self._pending_auto.pop(user.id, None)
                try:
                    segment = str(state.get("segment") or "all")
                    job = queue_broadcast(self.app, user.id, state["body"], segment)
                    job["recipients"] = state["recipients"]
                    await self._save("os_broadcast_queue")
                    await callback.answer("Рассылка запущена.")
                    async def _send(uid, body):
                        await self.app.bot.send_message(chat_id=uid,text=body,parse_mode="HTML")
                        return True
                    result = await run_broadcast(self.app, job["id"], _send)
                    await self._save("os_broadcast_done")
                    await msg.edit_text(
                        f"Рассылка завершена: отправлено <b>{result.get('sent', 0)}</b>, ошибок <b>{result.get('failed', 0)}</b>, блокировок <b>{result.get('blocked', 0)}</b>.",
                        parse_mode="HTML", reply_markup=None,
                    )

                except Exception as exc:
                    await callback.answer(str(exc)[:160], show_alert=True)
                return

            if action == "adm_bc" and len(parts) >= 3:
                segment = parts[2]
                self._pending_auto[user.id] = {
                    "step": "broadcast_text",
                    "segment": segment,
                    "_ts": time.time(),
                }
                body = (
                    f"<b>BROADCAST · {html.escape(segment)}</b>\n"
                    f"{HR}\n"
                    f"Отправь текст объявления следующим сообщением.\n"
                    f"/cancel — отмена"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:adm_notify")],
                ])
                await self._edit(msg, body, kb)
                await callback.answer()
                return

            # Stale / unknown action
            await callback.answer("Устаревшая кнопка. Открой OS заново.", show_alert=True)
            text, kb = self.render_main(user)
            await self._edit(msg, text, kb)

        except (ValueError, PermissionError) as exc:
            await callback.answer(str(exc)[:150],show_alert=True)
        except Exception as exc:
            print(f"[KUMAR OS] {type(exc).__name__}")
            try:
                await callback.answer("Ошибка. Открой /kumaros", show_alert=True)
            except Exception:
                pass

    async def _do_buy_pro(self, callback: types.CallbackQuery):
        user = callback.from_user
        if not user:
            return

        # Ignore callback spoofing: only the clicking user can buy for themselves
        econ = self._econ(user.id, user.first_name)

        try:
            result = await purchase_pro(user.id, econ)
        except PurchaseError as e:
            await callback.answer(str(e), show_alert=True)
            # Refresh plan screen so UI stays consistent
            text, kb = self.render_plan(user)
            await self._edit(callback.message, text, kb)
            return

        await self._save("os_buy_pro")

        text = (
            f"<b>PRO АКТИВИРОВАН</b>\n"
            f"{HR}\n"
            f"Списано            <code>{result['price']:,}</code>\n"
            f"Баланс был         <code>{result['balance_before']:,}</code>\n"
            f"Баланс стал        <code>{result['balance_after']:,}</code>\n"
            f"{HR_THIN}\n"
            f"Тариф              <b>PRO</b>\n"
            f"Покупка разовая — повторно не списывается.\n"
            f"{HR}"
        )
        rows = [
            [InlineKeyboardButton(text="Открыть модули", callback_data="kumar_os:modules")],
            [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")],
        ]
        await self._edit(callback.message, text, InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer("PRO активирован")


    async def show_from_menu(self, message: types.Message, user_id: int, edit: bool = True):
        class _U:
            def __init__(self, uid):
                self.id = uid
                self.first_name = None

        if message.chat.type != "private" or message.chat.id != user_id:
            await message.answer("Открой /kumaros в личном чате.")
            return
        user = _U(user_id)
        user.first_name = self._econ(user_id).get("name") or None
        text, kb = self.render_main(user)
        await self._save("os_open")
        if edit and message:
            await self._edit(message, text, kb)
            return
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
