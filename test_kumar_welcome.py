import unittest

import kumar_welcome as W


class WelcomeFlagTests(unittest.TestCase):
    def test_new_player_gets_welcome_once(self):
        econ = {}
        self.assertTrue(W.needs_welcome(econ))
        W.mark_welcomed(econ)
        self.assertFalse(W.needs_welcome(econ))

    def test_bad_economy_value_is_treated_as_new(self):
        self.assertTrue(W.needs_welcome(None))


class WelcomeTextTests(unittest.TestCase):
    def test_explains_how_to_open_miniapp(self):
        t = W.welcome_text(miniapp_on=True)
        self.assertIn("Открыть Кумар Мини-апп", t)
        self.assertIn("/app", t)
        self.assertIn("20–30 секунд", t)

    def test_explains_personal_kumar_and_limits(self):
        t = W.welcome_text(miniapp_on=True)
        self.assertIn("Личный Kumar", t)
        self.assertIn("Kumar OS", t)
        self.assertIn(".поиск", t)
        self.assertIn(".автокоманда", t)
        self.assertIn("Подключить аккаунт", t)
        self.assertNotIn("отдельном сервере", t)

    def test_wishes_good_luck(self):
        self.assertIn("Удачи", W.welcome_text(miniapp_on=True))

    def test_miniapp_off_variant_does_not_promise_button(self):
        t = W.welcome_text(miniapp_on=False)
        self.assertNotIn("Открыть Кумар Мини-апп", t)
        self.assertIn("WEBAPP_URL", t)

    def test_fits_telegram_limit(self):
        self.assertLess(len(W.welcome_text(miniapp_on=True)), 4096)


class SourceGuardTests(unittest.TestCase):
    """bot.py и kumar_webapp.py не импортируются в тестах (нет aiogram/aiohttp): проверяем текст."""

    def read(self, name):
        with open(name, encoding="utf-8") as f:
            return f.read()

    def test_start_sends_welcome_only_in_private_and_once(self):
        src = self.read("bot.py")
        self.assertIn("kumar_welcome.needs_welcome(econ)", src)
        self.assertIn('message.chat.type == "private"', src)
        self.assertIn("kumar_welcome.mark_welcomed(econ)", src)

    def test_get_me_saves_only_when_accrual_changed(self):
        src = self.read("kumar_webapp.py")
        self.assertIn("if self.B.accrue_kebab_shops():", src)

    def test_client_has_timeout_and_boot_retry(self):
        src = self.read("kumar_app.html")
        self.assertIn("AbortController", src)
        self.assertIn("for(let i=0;i<4;i++)", src)


if __name__ == "__main__":
    unittest.main()
