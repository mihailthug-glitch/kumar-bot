import json
import re
import unittest
from pathlib import Path

from kumar_core.benchmark_scoring import SCORE_FIELDS, score_benchmark_rows


BENCHMARK_PATH = Path(__file__).parent / "benchmarks" / "kumar_ru_quality.json"
with BENCHMARK_PATH.open(encoding="utf-8") as handle:
    BENCHMARK = json.load(handle)


class RussianQualityBenchmarkDatasetTests(unittest.TestCase):
    def test_benchmark_contains_thirty_unique_russian_cases(self):
        cases = BENCHMARK["cases"]
        self.assertEqual(len(cases), 30)
        self.assertEqual(len({case["id"] for case in cases}), 30)
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertRegex(case["prompt"], r"[А-Яа-яЁё]")
                self.assertTrue(case["must_have"])
                self.assertTrue(case["must_avoid"])

    def test_each_category_has_five_cases(self):
        counts = {}
        for case in BENCHMARK["cases"]:
            counts[case["category"]] = counts.get(case["category"], 0) + 1
        self.assertEqual(len(counts), 6)
        self.assertEqual(set(counts.values()), {5})

    def test_scoring_is_consistent_and_totals_ten_points(self):
        dimensions = BENCHMARK["scoring_dimensions"]
        self.assertEqual(len(dimensions), 5)
        self.assertEqual(sum(item["max"] for item in dimensions), 10)
        self.assertEqual(set(BENCHMARK["scoring_guide"]), {"0", "1", "2"})

    def test_benchmark_excludes_image_and_code_generation_tasks(self):
        combined = " ".join(case["prompt"].lower() for case in BENCHMARK["cases"])
        self.assertIn("программу", combined)
        self.assertIn("изображение", combined)
        self.assertNotIn("напиши код", combined)
        self.assertNotIn("сгенерируй код", combined)

class RussianBenchmarkScoringTests(unittest.TestCase):
    def test_scores_are_aggregated_across_categories(self):
        rows = [
            {"id": "ru-01", "category": "объяснение", **{field: "2" for field in SCORE_FIELDS}},
            {"id": "ru-02", "category": "расчёты", **{field: "1" for field in SCORE_FIELDS}},
        ]
        summary = score_benchmark_rows(rows)
        self.assertEqual(summary["points"], 15)
        self.assertEqual(summary["maximum"], 20)
        self.assertEqual(summary["percentage"], 75.0)
        self.assertEqual(summary["categories"]["объяснение"]["percentage"], 100.0)
        self.assertEqual(summary["dimensions"]["score_accuracy"]["percentage"], 75.0)
        self.assertEqual(summary["cases"][0]["scores"]["score_russian"], 2)

    def test_incomplete_or_out_of_range_scores_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "не заполнена оценка"):
            score_benchmark_rows([{"id": "ru-03", "category": "логика"}])
        invalid = {"id": "ru-04", "category": "логика", **{field: "2" for field in SCORE_FIELDS}}
        invalid["score_russian"] = "3"
        with self.assertRaisesRegex(ValueError, "должна быть 0, 1 или 2"):
            score_benchmark_rows([invalid])


    def test_empty_and_duplicate_reports_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Нет сценариев"):
            score_benchmark_rows([])
        full = {"id": "ru-05", "category": "логика", **{field: "2" for field in SCORE_FIELDS}}
        with self.assertRaisesRegex(ValueError, "повторяется ID"):
            score_benchmark_rows([full, full])

    def test_fractional_scores_are_rejected_instead_of_truncated(self):
        invalid = {"id": "ru-06", "category": "логика", **{field: "2" for field in SCORE_FIELDS}}
        invalid["score_accuracy"] = "1.5"
        with self.assertRaisesRegex(ValueError, "должна быть 0, 1 или 2"):
            score_benchmark_rows([invalid])

    def test_reviewer_notes_are_preserved(self):
        row = {"id": "ru-07", "category": "стиль", "review_notes": "Неестественная формулировка"}
        row.update({field: "1" for field in SCORE_FIELDS})
        result = score_benchmark_rows([row])
        self.assertEqual(result["cases"][0]["review_notes"], "Неестественная формулировка")

if __name__ == "__main__":
    unittest.main()
