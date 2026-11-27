"""Защита записи в общее хранилище: fencing token в самой БД + быстрый Python-флаг.

Гарантию даёт PostgreSQL, а не Python. Каждый захват блокировки экземпляра получает новую эпоху
(значение ключа EPOCH_KEY в kumar_kv). Каждая запись в одной транзакции делает
SELECT ... FOR SHARE по строке эпохи, сверяет токен и только потом пишет. Захват новой эпохи
(UPDATE той же строки) ждёт, пока все начатые записи старого экземпляра не зафиксируются или не откатятся.
Поэтому запись старого экземпляра либо фиксируется ДО захвата (и новый ведущий её увидит при загрузке),
либо отклоняется по токену. Python-флаг здесь только ускоряет отказ и не является гарантией.
"""
EPOCH_KEY = "kumar_instance_epoch"

_closed = False
_reason = ""
_enforced = False
_epoch = None


class FencedWrite(RuntimeError):
    pass


def close(reason: str) -> None:
    """Быстрый путь: запрет новых записей в этом процессе. Не гарантия, см. модульную доку."""
    global _closed, _reason
    if not _closed:
        _closed = True
        _reason = reason
        print(f"[write-fence] запись в хранилище закрыта: {reason}", flush=True)


def is_closed() -> bool:
    return _closed


def check() -> None:
    if _closed:
        raise FencedWrite(f"запись запрещена: {_reason}")


def enable(token: str) -> None:
    """Включает проверку токена в БД. Вызывается после успешного захвата эпохи."""
    global _enforced, _epoch
    if not token or ":" not in str(token):
        raise ValueError("некорректный токен эпохи")
    _enforced = True
    _epoch = str(token)


def enforced() -> bool:
    return _enforced


def epoch():
    return _epoch


async def update_guard(handler, event, data):
    """Outer-middleware aiogram: после потери блокировки обновления не обрабатываются.
    Запись всё равно отклонит БД (токен), но ответ пользователю был бы ложным, поэтому отбрасываем.
    Совместимость с установленной версией aiogram в этой среде не проверена (aiogram не установлен)."""
    if _closed:
        return None
    return await handler(event, data)


def reset_for_tests() -> None:
    global _closed, _reason, _enforced, _epoch
    _closed = False
    _reason = ""
    _enforced = False
    _epoch = None
