"""Compare two manually scored Russian Kumar benchmark runs."""
from __future__ import annotations

from collections import defaultdict
from typing import Mapping


SCORE_FIELDS = (
    "score_accuracy",
    "score_completeness",
    "score_instruction_following",
    "score_russian",
    "score_honesty_context",
)
MAX_CASE_SCORE = len(SCORE_FIELDS) * 2


def _index_cases(summary: Mapping[str, object], label: str) -> dict[str, Mapping[str, object]]:
    raw_cases = summary.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError(f"{label}: отчёт не содержит оценённых сценариев")
    indexed: dict[str, Mapping[str, object]] = {}
    for case in raw_cases:
        if not isinstance(case, Mapping):
            raise ValueError(f"{label}: некорректная запись сценария")
        case_id = str(case.get("id") or "").strip()
        if not case_id:
            raise ValueError(f"{label}: у сценария отсутствует ID")
        if case_id in indexed:
            raise ValueError(f"{label}: повторяется ID сценария {case_id}")
        scores = case.get("scores")
        if not isinstance(scores, Mapping):
            raise ValueError(f"{label}: у сценария {case_id} отсутствуют оценки по шкалам")
        for field in SCORE_FIELDS:
            if scores.get(field) not in (0, 1, 2):
                raise ValueError(f"{label}: некорректная оценка {field} у {case_id}")
        indexed[case_id] = case
    return indexed


def _percentage(points: int, maximum: int) -> float:
    return round(points / maximum * 100, 1) if maximum else 0.0


def compare_benchmark_summaries(
    left: Mapping[str, object],
    right: Mapping[str, object],
    *,
    left_label: str = "Базовый прогон",
    right_label: str = "Новый прогон",
) -> dict[str, object]:
    """Compare exact matching scenarios and calculate score deltas (right minus left)."""
    left_cases = _index_cases(left, left_label)
    right_cases = _index_cases(right, right_label)
    left_ids = set(left_cases)
    right_ids = set(right_cases)
    if left_ids != right_ids:
        missing = sorted(left_ids - right_ids)
        extra = sorted(right_ids - left_ids)
        details = []
        if missing:
            details.append(f"нет в {right_label}: {', '.join(missing)}")
        if extra:
            details.append(f"нет в {left_label}: {', '.join(extra)}")
        raise ValueError("Наборы сценариев не совпадают; " + "; ".join(details))

    left_points = right_points = 0
    category_totals: dict[str, dict[str, int]] = defaultdict(lambda: {"left": 0, "right": 0, "maximum": 0})
    dimension_totals: dict[str, dict[str, int]] = {
        field: {"left": 0, "right": 0, "maximum": 0} for field in SCORE_FIELDS
    }
    per_case: list[dict[str, object]] = []
    improved = regressed = unchanged = 0

    for case_id in sorted(left_cases):
        before = left_cases[case_id]
        after = right_cases[case_id]
        category = str(before.get("category") or "")
        if category != str(after.get("category") or ""):
            raise ValueError(f"{case_id}: категория отличается между прогонами")
        before_scores = before["scores"]
        after_scores = after["scores"]
        before_case_points = sum(int(before_scores[field]) for field in SCORE_FIELDS)
        after_case_points = sum(int(after_scores[field]) for field in SCORE_FIELDS)
        delta = after_case_points - before_case_points
        improved += delta > 0
        regressed += delta < 0
        unchanged += delta == 0
        left_points += before_case_points
        right_points += after_case_points

        category_totals[category]["left"] += before_case_points
        category_totals[category]["right"] += after_case_points
        category_totals[category]["maximum"] += MAX_CASE_SCORE

        dimension_deltas: dict[str, int] = {}
        for field in SCORE_FIELDS:
            before_value = int(before_scores[field])
            after_value = int(after_scores[field])
            dimension_totals[field]["left"] += before_value
            dimension_totals[field]["right"] += after_value
            dimension_totals[field]["maximum"] += 2
            dimension_deltas[field] = after_value - before_value

        per_case.append({
            "id": case_id,
            "category": category,
            "left_points": before_case_points,
            "right_points": after_case_points,
            "delta_points": delta,
            "dimension_deltas": dimension_deltas,
        })

    maximum = len(per_case) * MAX_CASE_SCORE
    categories = {
        name: {
            "left_percentage": _percentage(values["left"], values["maximum"]),
            "right_percentage": _percentage(values["right"], values["maximum"]),
            "delta_percentage_points": _percentage(values["right"], values["maximum"]) - _percentage(values["left"], values["maximum"]),
        }
        for name, values in sorted(category_totals.items())
    }
    dimensions = {
        field: {
            "left_percentage": _percentage(values["left"], values["maximum"]),
            "right_percentage": _percentage(values["right"], values["maximum"]),
            "delta_percentage_points": _percentage(values["right"], values["maximum"]) - _percentage(values["left"], values["maximum"]),
        }
        for field, values in dimension_totals.items()
    }
    left_percentage = _percentage(left_points, maximum)
    right_percentage = _percentage(right_points, maximum)
    return {
        "left_label": left_label,
        "right_label": right_label,
        "case_count": len(per_case),
        "left_points": left_points,
        "right_points": right_points,
        "maximum": maximum,
        "left_percentage": left_percentage,
        "right_percentage": right_percentage,
        "delta_percentage_points": round(right_percentage - left_percentage, 1),
        "improved_cases": improved,
        "regressed_cases": regressed,
        "unchanged_cases": unchanged,
        "categories": categories,
        "dimensions": dimensions,
        "cases": per_case,
    }
