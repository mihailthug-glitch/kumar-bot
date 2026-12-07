import unittest

from kumar_core.benchmark_compare import SCORE_FIELDS, compare_benchmark_summaries


def _summary(case_scores):
    cases = []
    for case_id, category, scores in case_scores:
        cases.append({
            "id": case_id,
            "category": category,
            "scores": dict(zip(SCORE_FIELDS, scores)),
        })
    points = sum(sum(scores) for _, _, scores in case_scores)
    maximum = len(cases) * 10
    return {
        "case_count": len(cases),
        "points": points,
        "maximum": maximum,
        "percentage": round(points / maximum * 100, 1) if maximum else 0,
        "cases": cases,
    }


class BenchmarkComparisonTests(unittest.TestCase):
    def test_comparison_reports_overall_category_and_dimension_deltas(self):
        before = _summary([
            ("ru-01", "объяснение", [1, 1, 1, 2, 1]),
            ("ru-02", "логика", [1, 1, 1, 2, 1]),
        ])
        after = _summary([
            ("ru-01", "объяснение", [2, 2, 2, 2, 2]),
            ("ru-02", "логика", [0, 1, 1, 2, 1]),
        ])
        result = compare_benchmark_summaries(before, after, left_label="A", right_label="B")
        self.assertEqual(result["left_points"], 12)
        self.assertEqual(result["right_points"], 15)
        self.assertEqual(result["delta_percentage_points"], 15.0)
        self.assertEqual(result["improved_cases"], 1)
        self.assertEqual(result["regressed_cases"], 1)
        self.assertEqual(result["dimensions"]["score_accuracy"]["delta_percentage_points"], 0.0)

    def test_scenario_sets_must_match_exactly(self):
        before = _summary([("ru-01", "логика", [1, 1, 1, 1, 1])])
        after = _summary([("ru-02", "логика", [1, 1, 1, 1, 1])])
        with self.assertRaisesRegex(ValueError, "Наборы сценариев не совпадают"):
            compare_benchmark_summaries(before, after)

    def test_category_mismatch_is_rejected(self):
        before = _summary([("ru-01", "логика", [1, 1, 1, 1, 1])])
        after = _summary([("ru-01", "объяснение", [1, 1, 1, 1, 1])])
        with self.assertRaisesRegex(ValueError, "категория отличается"):
            compare_benchmark_summaries(before, after)

    def test_duplicate_ids_and_missing_dimension_scores_are_rejected(self):
        duplicate = _summary([
            ("ru-01", "логика", [1, 1, 1, 1, 1]),
            ("ru-01", "логика", [1, 1, 1, 1, 1]),
        ])
        valid = _summary([("ru-01", "логика", [1, 1, 1, 1, 1])])
        with self.assertRaisesRegex(ValueError, "повторяется ID"):
            compare_benchmark_summaries(duplicate, valid)
        broken = _summary([("ru-01", "логика", [1, 1, 1, 1, 1])])
        del broken["cases"][0]["scores"]["score_russian"]
        with self.assertRaisesRegex(ValueError, "некорректная оценка"):
            compare_benchmark_summaries(valid, broken)


if __name__ == "__main__":
    unittest.main()
