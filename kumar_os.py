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
    get_limits,
)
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

OWNER_ID = 8647510533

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


class KumarOSManager:
    def __init__(self, dp, app):
        self.dp = dp
        self.app = app
        self._pending_auto: dict[int, dict] = {}  # user_id -> wizard state
        self._PENDING_TTL = 600  # seconds

        dp.callback_query.register(self.callback_handler, F.data.startswith("kumar_os:"))
        dp.message.register(self.cmd_kumar_os, Command("kumaros", "os", "кумарос"))
        dp.message.register(self.cmd_grant_ultra, Command("grantultra"))
        dp.message.register(self.cmd_os_admin, Command("osadmin", "osplan"))
        dp.message.register(self.on_auto_text, F.text)

    # ------------------------------------------------------------------
    # Host bridge
    # ------------------------------------------------------------------

    def _econ(self, user_id: int, name: str | None = None) -> dict:
        e = self.app.get_user_economy(user_id, name)
        ensure_os_fields(e)
        return e

    async def _save(self, reason: str = "KUMAR OS") -> None:
        await self.app.save_memory_to_storage(reason=reason)

    def _is_admin(self, user_id: int) -> bool:
        return self.app.is_admin(user_id) or self.app.is_owner(user_id)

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
        record_open(econ)
        plan = get_plan(econ)
        stats = get_stats_summary(econ)
        name = self._name(user)
        modules_on = int(stats.get("modules_on", 0))
        autos = int(stats.get("automations", 0))
        opens = int(stats.get("opens", 0))

        # Soft "AI requests" proxy from existing stats / history length
        ai_hits = int(stats.get("module_toggles", 0)) + opens

        status = "OPERATIONAL"
        if plan == PLAN_ULTRA:
            status = "PRIORITY"
        elif plan == PLAN_PRO:
            status = "ENHANCED"

        text = (
            f"<b>KUMAR OS</b>\n"
            f"<code>PERSONAL CONTROL CENTER</code>\n"
            f"{HR}\n"
            f"Привет, <b>{name}</b>\n\n"
            f"<b>ТАРИФ</b>\n"
            f"{_plan_card(plan)}\n"
            f"{HR_THIN}\n"
            f"<b>Система</b>\n"
            f"Модули активны     <code>{modules_on}</code>\n"
            f"Запросы ИИ         <code>{ai_hits}</code>\n"
            f"Автоматизации      <code>{autos}</code>\n"
            f"Статус             <code>{status}</code>\n"
            f"{HR}"
        )

        rows: list[list[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton(text="ИИ-центр", callback_data="kumar_os:ai"),
                InlineKeyboardButton(text="Аккаунты", callback_data="kumar_os:accounts"),
            ],
            [
                InlineKeyboardButton(text="Автоматизации", callback_data="kumar_os:autos"),
                InlineKeyboardButton(text="Модули", callback_data="kumar_os:modules"),
            ],
            [
                InlineKeyboardButton(text="Статистика", callback_data="kumar_os:stats"),
                InlineKeyboardButton(text="Настройки", callback_data="kumar_os:settings"),
            ],
            [
                InlineKeyboardButton(text="Мой тариф", callback_data="kumar_os:plan"),
                InlineKeyboardButton(text="История", callback_data="kumar_os:history"),
            ],
            [InlineKeyboardButton(text="← Kumar", callback_data="menu:main")],
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_plan(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        plan = get_plan(econ)
        bal = int(econ.get("balance", 0))
        plan_ts = float(econ.get("os_plan_ts") or 0)
        since = "—"
        if plan_ts > 0 and plan != PLAN_FREE:
            days = max(0, int((time.time() - plan_ts) / 86400))
            since = f"{days} дн."

        text = (
            f"<b>МОЙ ТАРИФ</b>\n"
            f"{HR}\n"
            f"{_plan_card(plan)}\n\n"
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

        rows.append([InlineKeyboardButton(text="Сравнение тарифов", callback_data="kumar_os:compare")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_compare(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        cur = _plan_tag(get_plan(econ))

        text = (
            f"<b>СРАВНЕНИЕ ТАРИФОВ</b>\n"
            f"{HR}\n"
            f"<b>FREE</b>  ·  базовый доступ\n"
            f"  настройки · базовый ИИ · простая статистика\n\n"
            f"<b>PRO</b>  ·  {PRO_PRICE:,} напасов (разово)\n"
            f"  модули · расширенный ИИ · автоматизации\n"
            f"  расширенная статистика и история\n\n"
            f"<b>ULTRA</b>  ·  только через @mcvixer\n"
            f"  всё из PRO + эксклюзивные модули\n"
            f"  приоритетный режим\n"
            f"{HR_THIN}\n"
            f"Текущий уровень: <code>{cur}</code>"
        )
        rows: list[list[InlineKeyboardButton]] = []
        if get_plan(econ) == PLAN_FREE:
            rows.append([InlineKeyboardButton(
                text=f"Разблокировать PRO · {PRO_PRICE:,}",
                callback_data="kumar_os:buy_pro",
            )])
        rows.append([InlineKeyboardButton(text="← Тариф", callback_data="kumar_os:plan")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_modules(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        plan = get_plan(econ)
        limits = get_limits(plan)
        cards = list_module_cards(econ)
        on_n = sum(1 for c in cards if c["state"] == "ON")
        lines = [
            f"<b>МОДУЛИ</b>",
            f"<code>{_plan_tag(plan)}</code>  ·  активно <code>{on_n}/{limits.get('max_modules_on', 3)}</code>",
            HR,
        ]
        rows: list[list[InlineKeyboardButton]] = []
        for c in cards:
            st = c["state"]
            title = html.escape(c["title"])
            desc = html.escape(c["desc"][:60])
            req = ""
            if st == "LOCK":
                req = f"  · {_plan_tag(c['min_plan'])}"
            elif st == "DEV":
                req = "  · в разработке"
            elif c["status"] == "partial":
                req = "  · partial"
            lines.append(f"<code>{st:5}</code>  <b>{title}</b>{req}")
            lines.append(f"         {desc}")
            if c["toggleable"]:
                label = f"{'Выкл' if c['enabled'] else 'Вкл'} · {c['title'][:18]}"
                rows.append([InlineKeyboardButton(
                    text=label,
                    callback_data=f"kumar_os:mod:{c['id']}:{'0' if c['enabled'] else '1'}",
                )])
            elif st == "DEV":
                rows.append([InlineKeyboardButton(
                    text=f"В разработке · {c['title'][:16]}",
                    callback_data="kumar_os:modules",
                )])
        lines.append(HR)
        rows.extend(self._nav())
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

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
            text += f"\n<code>advanced_ai</code> доступен с PRO"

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
        if not check_access(econ, "extended_stats"):
            text += f"\n<code>extended_stats</code> — PRO"

        rows = self._nav()
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_history(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        hist = get_history(econ, limit=10)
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

    def render_ai_center(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        s = get_settings(econ)
        plan = get_plan(econ)
        limits = get_limits(plan)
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
            for m in models[:3]:
                short = m.replace("gemini-", "g-")[:18]
                row.append(InlineKeyboardButton(
                    text=short,
                    callback_data=f"kumar_os:set:primary_model:{m[:40]}",
                ))
            if row:
                rows.append(row)
            if limits.get("backup_model") and len(models) > 1:
                row2 = []
                for m in models[1:4]:
                    short = m.replace("gemini-", "g-")[:18]
                    row2.append(InlineKeyboardButton(
                        text=f"b:{short}",
                        callback_data=f"kumar_os:set:backup_model:{m[:40]}",
                    ))
                if row2:
                    rows.append(row2)
            if limits.get("auto_failover"):
                rows.append([InlineKeyboardButton(
                    text=f"Failover · {'OFF' if s.get('auto_failover', True) else 'ON'}",
                    callback_data=f"kumar_os:set:auto_failover:{0 if s.get('auto_failover', True) else 1}",
                )])
        elif not limits.get("model_select"):
            rows.append([InlineKeyboardButton(text="Разблокировать PRO", callback_data="kumar_os:buy_pro")])

        rows.append([InlineKeyboardButton(text="AI-автоответчик", callback_data="menu:account_ai")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_accounts(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        info = account_summary(self.app, user.id)
        mod_on = check_module(econ, "account_manager")
        conn = "YES" if info.get("connected") else "NO"
        en = "YES" if info.get("enabled") else "NO"
        text = (
            f"<b>АККАУНТЫ</b>\n"
            f"{HR}\n"
            f"Модуль Account Manager  <code>{_on(mod_on)}</code>\n"
            f"Сессия подключена       <code>{conn}</code>\n"
            f"Клиент активен          <code>{en}</code>\n"
            f"{HR_THIN}\n"
            f"Авторизация и сессии — через\n"
            f"существующий AI-автоответчик.\n"
            f"OS не хранит вторую копию ключей.\n"
        )
        rows = [
            [InlineKeyboardButton(text="Открыть AI-автоответчик", callback_data="menu:account_ai")],
        ]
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

        limits = get_limits(get_plan(econ))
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
            for a in autos:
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
        lines = [f"<b>ЖУРНАЛ</b>  {name}", HR]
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
            rows.append([InlineKeyboardButton(
                text="Подтвердить покупку",
                callback_data="kumar_os:buy_pro_yes",
            )])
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
    # Commands
    # ------------------------------------------------------------------

    async def cmd_kumar_os(self, message: types.Message):
        user = message.from_user
        if not user:
            return
        text, kb = self.render_main(user)
        await self._save("os_open")
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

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
        if not message.from_user or not self._is_admin(message.from_user.id):
            await message.reply("Недостаточно прав.")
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
        if not user or not self._is_admin(user.id):
            await message.reply("Недостаточно прав.")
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
        admin = message.from_user
        econ = self._econ(target_id)
        old, new = await admin_set_plan(
            econ, plan, admin_id=admin.id, target_id=target_id,
        )
        await self._save(f"os_admin_{plan}")
        try:
            self.app.log_admin_action(
                f"{admin.id}: OS {old}->{new} for {target_id}"
            )
        except Exception:
            pass
        await message.reply(
            f"Тариф <code>{target_id}</code>: "
            f"<b>{_plan_tag(old)}</b> → <b>{_plan_tag(new)}</b>",
            parse_mode="HTML",
        )
        if new != old:
            try:
                await self.app.notify_user(
                    target_id,
                    f"<b>KUMAR OS</b>\nТариф изменён: <b>{_plan_tag(new)}</b>.",
                    parse_mode="HTML",
                )
            except Exception:
                pass

    async def on_auto_text(self, message: types.Message):
        self._purge_stale_pending()
        user = message.from_user
        if not user or user.id not in self._pending_auto:
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler
        if message.chat.type != "private":
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler

        state = self._pending_auto[user.id]
        step = state.get("step")
        text = (message.text or "").strip()
        if not text:
            return
        if text.lower() in ("/cancel", "отмена", "cancel"):
            self._pending_auto.pop(user.id, None)
            await message.reply("Отменено.")
            return

        if step == "name":
            state["name"] = text[:40]
            state["step"] = "trigger_value"
            # ask value depending on trigger
            tr = state.get("trigger_type", "manual")
            if tr in ("keyword", "text_match"):
                await message.reply("Ключевое слово / текст триггера:")
            elif tr == "schedule":
                await message.reply("Время (например 09:30 или cron-like):")
            elif tr == "system_event":
                await message.reply("Код события (например kebab_tick):")
            else:
                state["trigger_value"] = ""
                state["step"] = "condition_type"
                await self._send_condition_picker(message)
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
        state = self._pending_auto.pop(user.id, {}) or {}
        econ = self._econ(user.id, user.first_name)
        ok, msg = add_automation(
            econ,
            state.get("name", "Сценарий"),
            trigger_type=state.get("trigger_type", "manual"),
            trigger_value=state.get("trigger_value", ""),
            condition_type=state.get("condition_type", "always"),
            condition_value=state.get("condition_value", ""),
            action_type=state.get("action_type", "notify"),
            action_value=state.get("action_value", ""),
        )
        await self._save("os_automation")
        await message.reply("Сценарий создан." if ok else f"Ошибка: {msg}")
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

        try:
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
                text, kb = self.render_autos(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "ultra_info":
                text, kb = self.render_ultra_info(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "buy_pro":
                econ = self._econ(user.id)
                if get_plan(econ) != PLAN_FREE:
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
                ok, msg_txt = set_module(econ, mid, enable)
                if ok:
                    await self._save("os_module_toggle")
                    text, kb = self.render_modules(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("ON" if enable else "OFF")
                else:
                    await callback.answer(msg_txt, show_alert=True)
                return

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

            if action == "auto_new":
                econ = self._econ(user.id)
                if not check_access(econ, "automation_builder"):
                    await callback.answer("Нужен PRO", show_alert=True)
                    return
                # Step 1: pick trigger via buttons
                rows = []
                for tid, label in TRIGGERS.items():
                    rows.append([InlineKeyboardButton(
                        text=label,
                        callback_data=f"kumar_os:aw_trig:{tid}",
                    )])
                rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
                body = (
                    f"<b>НОВЫЙ СЦЕНАРИЙ</b>\n"
                    f"{HR}\n"
                    f"Шаг 1/4 — выбери триггер"
                )
                await self._edit(msg, body, InlineKeyboardMarkup(inline_keyboard=rows))
                await callback.answer()
                return

            if action == "aw_trig" and len(parts) >= 3:
                tid = parts[2]
                if tid not in TRIGGERS:
                    await callback.answer("Неизвестный триггер", show_alert=True)
                    return
                self._pending_auto[user.id] = {
                    "step": "name",
                    "trigger_type": tid,
                    "_ts": time.time(),
                }
                body = (
                    f"<b>НОВЫЙ СЦЕНАРИЙ</b>\n"
                    f"{HR}\n"
                    f"Триггер: <b>{html.escape(TRIGGERS[tid])}</b>\n\n"
                    f"Отправь <b>название</b> сценария сообщением.\n"
                    f"Отмена: /cancel"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")],
                ])
                await self._edit(msg, body, kb)
                await callback.answer()
                return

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
                if aid in ("notify", "draft_reply", "run_command", "ai_process"):
                    state["step"] = "action_value"
                    prompt = {
                        "notify": "Текст уведомления (или «.» для шаблона):",
                        "draft_reply": "Черновик ответа / инструкция:",
                        "run_command": "Команда без слэша (например free):",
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
                    # finalize without extra text
                    class _M:
                        pass
                    fake = message if False else callback.message
                    # finish inline
                    st = self._pending_auto.pop(user.id, {})
                    econ = self._econ(user.id, user.first_name)
                    ok, mtxt = add_automation(
                        econ,
                        st.get("name", "Сценарий"),
                        trigger_type=st.get("trigger_type", "manual"),
                        trigger_value=st.get("trigger_value", ""),
                        condition_type=st.get("condition_type", "always"),
                        condition_value=st.get("condition_value", ""),
                        action_type=aid,
                        action_value="",
                    )
                    await self._save("os_automation")
                    text, kb = self.render_autos(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("Создано" if ok else mtxt)
                    return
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
                if not auto or not auto.get("enabled"):
                    await callback.answer("Сценарий выключен или не найден", show_alert=True)
                    return
                # Safe manual run: only log + optional notify owner — no spam
                record_automation_run(econ, aid, note="manual_run")
                act = auto.get("action") if isinstance(auto.get("action"), dict) else {}
                if act.get("type") == "notify":
                    note = act.get("value") or f"Сценарий «{auto.get('name')}» сработал вручную"
                    try:
                        await self.app.notify_user(user.id, f"<b>AutoPilot</b>\n{html.escape(str(note)[:200])}", parse_mode="HTML")
                    except Exception:
                        pass
                elif act.get("type") == "log_event":
                    log_action(econ, f"auto_manual:{auto.get('name')}")
                await self._save("os_auto_run")
                text, kb = self.render_auto_log(user, aid)
                await self._edit(msg, text, kb)
                await callback.answer("Зафиксировано")
                return

            # Stale / unknown action
            await callback.answer("Устаревшая кнопка. Открой OS заново.", show_alert=True)
            text, kb = self.render_main(user)
            await self._edit(msg, text, kb)

        except Exception as exc:
            print(f"[KUMAR OS] {exc}")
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

        user = message.from_user or _U(user_id)
        text, kb = self.render_main(user)
        await self._save("os_open")
        if edit and message:
            await self._edit(message, text, kb)
            return
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
