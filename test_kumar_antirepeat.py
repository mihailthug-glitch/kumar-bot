import unittest

from kumar_antirepeat import has_banned, is_repetitive, overused_words, purge_memory, strip_banned


class AntiRepeatTest(unittest.TestCase):
    def test_banned(self):
        for text in ("жёсткий отжим", "кто не отжмет", "Кумар отжал", "надо отжать", "кучка пустых криков"):
            self.assertTrue(has_banned(text), text)
        for text in ("отжиг года", "пустой холодильник", "крик души"):
            self.assertFalse(has_banned(text), text)
        self.assertEqual(strip_banned("Привет. Тут отжим! Как сам?"), "Привет. Как сам?")

    def test_repeat(self):
        old = ["Район, как вы там сегодня поживаете?"]
        self.assertTrue(is_repetitive("Район, как вы там? Чё нового?", old))
        self.assertFalse(is_repetitive("Кто смотрел вчерашний матч, колитесь", old))
        self.assertIn("базар", overused_words(["базар тут", "опять базар", "ну и базар"]))

    def test_purge(self):
        memory = {"a": {"slang": ["отжим", "норм"]}}
        purge_memory(memory)
        self.assertEqual(memory["a"]["slang"], ["норм"])


if __name__ == "__main__":
    unittest.main()
