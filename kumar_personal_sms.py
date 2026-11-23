"""Вход личного аккаунта Кумара по номеру телефона и коду из Telegram (вместо QR).

Поток:
1. Игрок вводит номер в мини-аппе. Сервер просит Telegram отправить код (send_code_request).
   Код приходит игроку в сам Telegram (или по SMS), в бот его вводить не нужно.
2. Игрок вводит код в мини-аппе. Сервер делает sign_in.
3. Если включена облачная 2FA-пароль, мини-апп спрашивает его, пароль идёт по защищённому запросу.
4. Сессия сохраняется через QR.finish (шифрование + проверка, что это аккаунт самого игрока).

Незавершённые входы хранятся в том же словаре, что и у QR-модуля, поэтому finish() и cancel()
работают одинаково. Telethon импортируется лениво, чтобы модуль тестировался на поддельном клиенте.
"""
from __future__ import annotations

import logging
import re
import time

log = logging.getLogger("kumar.personal_sms")

import kumar_personal_qr as QR

PHONE_RE = re.compile(r"\+?\d{7,15}")
CODE_RE = re.compile(r"\d{5,6}")


def _normalize_phone(raw: str) -> str:
    phone = re.sub(r"[\s\-()]", "", str(raw or ""))
    if not PHONE_RE.fullmatch(phone):
        raise QR.QrError("Номер в формате +79991234567. Укажи код страны.")
    return phone if phone.startswith("+") else "+" + phone


def _errors():
    from telethon.errors import (FloodWaitError, PhoneCodeExpiredError,
                                 PhoneCodeInvalidError, PhoneNumberInvalidError,
                                 SessionPasswordNeededError)
    return {"flood": FloodWaitError, "expired": PhoneCodeExpiredError,
            "invalid": PhoneCodeInvalidError, "bad_phone": PhoneNumberInvalidError,
            "twofa": SessionPasswordNeededError}


async def start(uid: int, phone: str, *, factory=None, now: float | None = None,
                errors=None) -> dict:
    uid = int(uid)
    now = time.time() if now is None else now
    phone = _normalize_phone(phone)
    QR._drop_expired(now)
    await QR._close(uid)
    api_id, api_hash = QR.api_credentials()
    client = await (factory or QR._default_factory)(api_id, api_hash)
    await client.connect()
    err = errors or _errors()
    try:
        sent = await client.send_code_request(phone)
    except err["bad_phone"]:
        await client.disconnect()
        raise QR.QrError("Telegram не принял этот номер. Проверь цифры и код страны.")
    except err["flood"] as e:
        await client.disconnect()
        raise QR.QrError(f"Слишком много попыток. Подожди {getattr(e, 'seconds', 60)} сек.")
    except Exception as e:
        log.exception("send_code_request failed: %s", type(e).__name__)
        await client.disconnect()
        raise QR.QrError(f"Telegram не отправил код ({type(e).__name__}). Попробуй позже.")
    QR._PENDING[uid] = {"client": client, "api_id": api_id, "api_hash": api_hash,
                        "t": now, "refreshed": now, "phone": phone,
                        "phone_code_hash": sent.phone_code_hash, "password": False}
    return {"state": "code", "msg": "Код отправлен: " + _delivery(sent)}


def _delivery(sent) -> str:
    kind = type(getattr(sent, "type", None)).__name__
    if "Sms" in kind:
        return "SMS на номер."
    if "App" in kind:
        return "в приложение Telegram на твоём действующем устройстве (сообщение от «Telegram» в чатах)."
    if "Call" in kind:
        return "голосовым звонком."
    return "в Telegram или по SMS, проверь сообщения от «Telegram»."


async def code(uid: int, code_value: str, *, now: float | None = None, errors=None) -> dict:
    uid = int(uid)
    now = time.time() if now is None else now
    p = QR._PENDING.get(uid)
    if not p or "phone_code_hash" not in p:
        raise QR.QrError("Сначала запроси код.")
    if now - p["t"] > QR.PENDING_TTL:
        await QR._close(uid)
        raise QR.QrError("Время входа вышло. Начни заново.")
    value = re.sub(r"\D", "", str(code_value or ""))
    if not CODE_RE.fullmatch(value):
        raise QR.QrError("Введи код из Telegram цифрами.")
    err = errors or _errors()
    try:
        await p["client"].sign_in(phone=p["phone"], code=value,
                                  phone_code_hash=p["phone_code_hash"])
    except err["twofa"]:
        p["password"] = True
        return {"state": "need_password"}
    except err["invalid"]:
        raise QR.QrError("Код не подошёл. Проверь и введи ещё раз.")
    except err["expired"]:
        await QR._close(uid)
        raise QR.QrError("Код устарел. Запроси новый.")
    except Exception:
        raise QR.QrError("Не получилось войти. Начни заново.")
    return {"state": "confirmed"}


async def password(uid: int, pwd: str, *, now: float | None = None) -> dict:
    """Облачный пароль 2FA. Логика та же, что в QR.password, но поле уже знакомо."""
    return await QR.password(uid, pwd, now=now)


def phone_of(uid: int) -> str | None:
    p = QR._PENDING.get(int(uid))
    return p.get("phone") if p else None
