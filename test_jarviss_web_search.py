import asyncio
import unittest
from unittest.mock import patch

from kumar_core.web_search import _DuckDuckGoParser, _GoogleSearchParser, _search_sync, search_web, should_search_web


class JarvissWebSearchTests(unittest.TestCase):
    def test_searches_explicit_internet_requests(self):
        self.assertTrue(should_search_web("Поищи в интернете, есть ли iPhone 18"))
        self.assertTrue(should_search_web("Загугли дату выхода нового телефона"))
        self.assertTrue(should_search_web("Найди мне расписание автобусов в интернете"))
        self.assertTrue(should_search_web("Проверь в сети последние изменения"))

    def test_searches_time_sensitive_questions(self):
        self.assertTrue(should_search_web("Есть ли уже iPhone 18?"))
        self.assertTrue(should_search_web("Сколько сейчас стоит PlayStation 5?"))

    def test_searches_device_questions_when_asr_drops_short_words(self):
        self.assertTrue(should_search_web("Есть айфон 18?"))
        self.assertTrue(should_search_web("Айфон 18 уже вышел"))
        self.assertTrue(should_search_web("Is iPhone 18 available?"))

    def test_skips_stable_general_questions(self):
        self.assertFalse(should_search_web("Объясни, что такое оперативная память"))
        self.assertFalse(should_search_web("Открой YouTube"))
        self.assertFalse(should_search_web("Открой iPhone"))

    def test_failed_search_has_explicit_unavailable_status(self):
        with patch("kumar_core.web_search._search_sync", side_effect=TimeoutError()):
            outcome = asyncio.run(search_web("Есть ли iPhone 18?"))
        self.assertEqual(outcome.status, "unavailable")
        self.assertEqual(outcome.result_count, 0)
        self.assertIn("НЕДОСТУПЕН", outcome.context)

    def test_empty_search_has_explicit_no_results_status(self):
        with patch("kumar_core.web_search._search_sync", return_value=[]):
            outcome = asyncio.run(search_web("Есть ли iPhone 18?"))
        self.assertEqual(outcome.status, "no_results")
        self.assertEqual(outcome.result_count, 0)

    def test_successful_search_returns_count_and_prompt_context(self):
        results = [{
            "title": "Apple debuts iPhone 18 Pro",
            "url": "https://www.apple.com/newsroom/example",
            "snippet": "iPhone 18 Pro is available.",
        }]
        with patch("kumar_core.web_search._search_sync", return_value=results):
            outcome = asyncio.run(search_web("Есть ли iPhone 18?"))
        self.assertEqual(outcome.status, "ok")
        self.assertEqual(outcome.result_count, 1)
        self.assertIn("Apple debuts iPhone 18 Pro", outcome.context)

    def test_parses_result_title_snippet_and_redirect_url(self):
        parser = _DuckDuckGoParser()
        parser.feed(
            '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fphone">'
            'Новый телефон <b>объявлен</b></a>'
            '<div class="result__snippet"><span>Подтверждённая информация</span> о модели.</div>'
        )
        self.assertEqual(len(parser.results), 1)
        self.assertEqual(parser.results[0]["title"], "Новый телефон объявлен")
        self.assertEqual(parser.results[0]["url"], "https://example.com/phone")
        self.assertIn("Подтверждённая информация", parser.results[0]["snippet"])


    def test_falls_back_to_bing_when_duckduckgo_fails(self):
        results = [{"title": "Bing result", "url": "https://example.com/bing", "snippet": "Fallback result"}]
        with patch("kumar_core.web_search._search_duckduckgo_sync", side_effect=TimeoutError()), patch("kumar_core.web_search._search_bing_sync", return_value=results):
            self.assertEqual(_search_sync("test query"), results)

    def test_falls_back_to_bing_when_duckduckgo_returns_empty(self):
        results = [{"title": "Bing result", "url": "https://example.com/bing", "snippet": "Fallback result"}]
        with patch("kumar_core.web_search._search_duckduckgo_sync", return_value=[]), patch("kumar_core.web_search._search_bing_sync", return_value=results):
            self.assertEqual(_search_sync("test query"), results)


    def test_parses_google_organic_results_without_css_class_dependencies(self):
        parser = _GoogleSearchParser()
        parser.feed(
            '<a href="https://example.com/latest"><h3>Свежая новость <b>сегодня</b></h3></a>'
            '<a href="/url?q=https%3A%2F%2Fexample.org%2Fguide&sa=U"><h3>Инструкция</h3></a>'
            '<a href="https://www.google.com/search?q=more"><h3>Google navigation</h3></a>'
        )
        self.assertEqual(len(parser.results), 2)
        self.assertEqual(parser.results[0]["url"], "https://example.com/latest")
        self.assertEqual(parser.results[0]["title"], "Свежая новость сегодня")
        self.assertEqual(parser.results[1]["url"], "https://example.org/guide")

    def test_uses_google_when_both_other_providers_return_empty(self):
        results = [{"title": "Google result", "url": "https://example.com/google", "snippet": ""}]
        with patch("kumar_core.web_search._search_duckduckgo_sync", return_value=[]), \
             patch("kumar_core.web_search._search_bing_sync", return_value=[]), \
             patch("kumar_core.web_search._search_google_sync", return_value=results):
            self.assertEqual(_search_sync("test query"), results)

    def test_reports_empty_only_after_all_providers_are_empty(self):
        with patch("kumar_core.web_search._search_duckduckgo_sync", return_value=[]), \
             patch("kumar_core.web_search._search_bing_sync", return_value=[]), \
             patch("kumar_core.web_search._search_google_sync", return_value=[]):
            self.assertEqual(_search_sync("test query"), [])

if __name__ == "__main__":
    unittest.main()
