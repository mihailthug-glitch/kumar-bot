import unittest

from kumar_core.web_search import _DuckDuckGoParser, should_search_web


class JarvissWebSearchTests(unittest.TestCase):
    def test_searches_explicit_internet_requests(self):
        self.assertTrue(should_search_web("Поищи в интернете, есть ли iPhone 18"))
        self.assertTrue(should_search_web("Загугли дату выхода нового телефона"))

    def test_searches_time_sensitive_questions(self):
        self.assertTrue(should_search_web("Есть ли уже iPhone 18?"))
        self.assertTrue(should_search_web("Сколько сейчас стоит PlayStation 5?"))

    def test_skips_stable_general_questions(self):
        self.assertFalse(should_search_web("Объясни, что такое оперативная память"))
        self.assertFalse(should_search_web("Открой YouTube"))

    def test_parses_result_title_snippet_and_redirect_url(self):
        parser = _DuckDuckGoParser()
        parser.feed(
            '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fphone">'
            'Новый телефон <b>объявлен</b></a>'
            '<a class="result__snippet">Подтверждённая информация о модели.</a>'
        )
        self.assertEqual(len(parser.results), 1)
        self.assertEqual(parser.results[0]["title"], "Новый телефон объявлен")
        self.assertEqual(parser.results[0]["url"], "https://example.com/phone")
        self.assertIn("Подтверждённая информация", parser.results[0]["snippet"])


if __name__ == "__main__":
    unittest.main()
