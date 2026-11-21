# Установка KUMAR OS 4.1

1. Сделай резервную копию репозитория и постоянного файла памяти/экономики.
2. Распакуй архив поверх проекта. Сохрани `.env`, токены, базу данных и настройки Render.
3. Установи зависимости: `pip install -r requirements.txt`.
4. Проверь Python: `python -m compileall -q .`.
5. Запусти тесты: `python -m unittest test_kumar_os_21 test_kumar_os_30 test_kumar_os_40 test_kumar_os_41 test_kumar_os_42 -v`.
6. Отправь изменения в GitHub (commit + push) и дождись успешного деплоя Render.
7. Открой Mini App в Telegram → KUMAR OS → Терминал → введи `help`. Можно также нажать кнопку `help` под консолью.

Не удаляй файл памяти: новые поля добавляются с безопасными дефолтами при инициализации профиля.
