"""Manual score aggregation for the Russian Kumar quality benchmark."""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Mapping


SCORE_FIELDS = (
    "score_accuracy",
    "score_completeness",
    "score_instruction_following",
    "score_russian",
    "score_honesty_context",
)
MAX_CASE_SCORE = len(SCORE_FIELDS) * 2


def score_benchmark_rows(rows: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Validate manually entered 0-2 scores and aggregate totals by category and dimension."""
    case_results: list[dict[str, object]] = []
    category_points: dict[str, int] = defaultdict(int)
    category_maximum: dict[str, int] = defaultdict(int)
    dimension_points: dict[str, int] = defaultdict(int)
    dimension_maximum: dict[str, int] = defaultdict(int)
    seen_ids: set[str] = set()
    total_points = 0

    for index, row in enumerate(rows, 1):
        case_id = str(row.get("id") or f"row-{index}").strip()
        if case_id in seen_ids:
            raise ValueError(f"{case_id}: повторяется ID сценария")
        seen_ids.add(case_id)
        category = str(row.get("category") or "Без категории").strip() or "Без категории"
        scores: dict[str, int] = {}
        for field in SCORE_FIELDS:
            raw = row.get(field)
            if raw is None or str(raw).strip() == "":
                raise ValueError(f"{case_id}: не заполнена оценка {field}")
            value_text = str(raw).strip()
            if value_text not in ("0", "1", "2"):
                raise ValueError(f"{case_id}: оценка {field} должна быть 0, 1 или 2")
            scores[field] = int(value_text)
            dimension_points[field] += scores[field]
            dimension_maximum[field] += 2

        points = sum(scores.values())
        case_result: dict[str, object] = {
            "id": case_id,
            "category": category,
            "points": points,
            "maximum": MAX_CASE_SCORE,
            "scores": scores,
        }
        review_notes = str(row.get("review_notes") or "").strip()
        if review_notes:
            case_result["review_notes"] = review_notes
        case_results.append(case_result)
        category_points[category] += points
        category_maximum[category] += MAX_CASE_SCORE
        total_points += points

    if not case_results:
        raise ValueError("Нет сценариев для подсчёта")

    maximum = len(case_results) * MAX_CASE_SCORE
    return {
        "case_count": len(case_results),
        "points": total_points,
        "maximum": maximum,
        "percentage": round(total_points / maximum * 100, 1),
        "dimensions": {
            field: {
                "points": dimension_points[field],
                "maximum": dimension_maximum[field],
                "percentage": round(dimension_points[field] / dimension_maximum[field] * 100, 1),
            }
            for field in SCORE_FIELDS
        },
        "categories": {
            name: {
                "points": category_points[name],
                "maximum": category_maximum[name],
                "percentage": round(category_points[name] / category_maximum[name] * 100, 1),
            }
            for name in sorted(category_points)
        },
        "cases": case_results,
    }
