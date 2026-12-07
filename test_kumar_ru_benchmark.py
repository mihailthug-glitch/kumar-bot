import json
import re
import unittest
from pathlib import Path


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


if __name__ == "__main__":
    unittest.main()
