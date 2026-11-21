"""Use the operator's own, locally authorized Telethon file on a self-hosted instance."""
import os
from pathlib import Path


def configured(uid):
    return str(uid) == os.getenv("KUMAR_LOCAL_TELEGRAM_ID", "").strip()


def local_client(uid):
    from telethon import TelegramClient
    if not configured(uid):
        raise ValueError("Локальное подключение не настроено для этого профиля.")
    path = Path(os.environ["KUMAR_LOCAL_SESSION_PATH"])
    if not path.is_absolute() or path.suffix != ".session" or not path.is_file():
        raise ValueError("Локальная сессия отсутствует.")
    if path.stat().st_mode & 0o077:
        raise ValueError("Файл сессии должен быть доступен только владельцу.")
    return TelegramClient(str(path), int(os.environ["KUMAR_LOCAL_API_ID"]), os.environ["KUMAR_LOCAL_API_HASH"])


def linked(record):
    return isinstance(record, dict) and bool(record.get("session_enc") or record.get("local_session"))

# Vault functionality is isolated from real Telegram account/session credentials.
def vault_set_pin(econ, pin, decoy=False):
    from kumar_os_vault import set_pin
    return set_pin(econ, pin, decoy=decoy)

def vault_unlock(econ, pin, now=None):
    from kumar_os_vault import unlock
    return unlock(econ, pin, now=now)
