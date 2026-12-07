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
    """Validate manually entered 0-2 scores and aggregate totals by category."""
    case_results: list[dict[str, object]] = []
    category_points: dict[str, int] = defaultdict(int)
    category_maximum: dict[str, int] = defaultdict(int)
    total_points = 0

    for index, row in enumerate(rows, 1):
        case_id = str(row.get("id") or f"row-{index}")
        category = str(row.get("category") or "Без категории")
        points = 0
        for field in SCORE_FIELDS:
            raw = row.get(field)
            if raw is None or str(raw).strip() == "":
                raise ValueError(f"{case_id}: не заполнена оценка {field}")
            try:
                value = int(str(raw).strip())
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{case_id}: оценка {field} должна быть 0, 1 или 2") from exc
            if value not in (0, 1, 2):
                raise ValueError(f"{case_id}: оценка {field} должна быть 0, 1 или 2")
            points += value

        case_results.append({"id": case_id, "category": category, "points": points, "maximum": MAX_CASE_SCORE})
        category_points[category] += points
        category_maximum[category] += MAX_CASE_SCORE
        total_points += points

    maximum = len(case_results) * MAX_CASE_SCORE
    return {
        "case_count": len(case_results),
        "points": total_points,
        "maximum": maximum,
        "percentage": round(total_points / maximum * 100, 1) if maximum else 0.0,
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
