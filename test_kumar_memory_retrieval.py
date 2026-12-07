import unittest

from kumar_core.memory_retrieval import exclude_active_messages, rank_memory_entries, tokenize


class MemoryRetrievalTests(unittest.TestCase):
    def test_russian_inflections_match(self):
        ranked = rank_memory_entries(
            "расскажи про работу на складе",
            ["Пользователь работал на складском комплексе", "Любит играть в шахматы"],
        )
        self.assertTrue(ranked)
        self.assertIn("склад", " ".join(tokenize(ranked[0][1])))

    def test_rare_specific_terms_rank_above_generic_overlap(self):
        ranked = rank_memory_entries(
            "проект Kumar Voice Server на Oracle",
            [
                "Пользователь обсуждал проект Kumar Voice Server на Oracle",
                "Пользователь часто обсуждал разные проекты и планы",
            ],
        )
        self.assertIn("Oracle", ranked[0][1])

    def test_excludes_recent_and_empty_entries(self):
        ranked = rank_memory_entries(
            "переезд в Люблин",
            ["Переезд в Люблин", "", "Переезд из Вроцлава в Люблин"],
            excluded=["Переезд в Люблин"],
        )
        self.assertEqual(len(ranked), 1)
        self.assertIn("Вроцлава", ranked[0][1])

    def test_no_shared_terms_returns_empty(self):
        self.assertEqual(rank_memory_entries("космос", ["люблю готовить"]), [])

    def test_limit_and_deterministic_ties(self):
        entries = ["про работу", "про работу", "про работу"]
        self.assertEqual(len(rank_memory_entries("работа", entries, limit=2)), 2)

    def test_active_messages_are_excluded_by_exact_body(self):
        active = ["Misha [id:123]: Я работаю на складе", "Кумар Напасович: Принял"]
        archived = [
            "[07.12 10:00] Misha: Я работаю на складе",
            "[07.12 10:01] Misha: Я работаю на складе уже год",
            "[07.12 10:02] Кумар Напасович: Принял",
        ]
        self.assertEqual(
            exclude_active_messages(active, archived),
            ["[07.12 10:01] Misha: Я работаю на складе уже год"],
        )

    def test_short_social_text_has_no_noise_tokens(self):
        self.assertEqual(tokenize("это как и что"), [])


if __name__ == "__main__":
    unittest.main()
