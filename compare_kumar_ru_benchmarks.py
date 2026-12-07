#!/usr/bin/env python3
"""Compare two manually scored Russian Kumar benchmark reports."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kumar_core.benchmark_compare import compare_benchmark_summaries


def main() -> int:
    parser = argparse.ArgumentParser(description="Сравнение двух русскоязычных прогонов Кумара")
    parser.add_argument("left_json", help="Первый JSON, созданный score_kumar_ru_benchmark.py")
    parser.add_argument("right_json", help="Второй JSON, созданный score_kumar_ru_benchmark.py")
    parser.add_argument("--left-label", default="Базовый прогон")
    parser.add_argument("--right-label", default="Новый прогон")
    parser.add_argument("--output", help="Путь для JSON-сравнения")
    args = parser.parse_args()
    try:
        left = json.loads(Path(args.left_json).read_text(encoding="utf-8"))
        right = json.loads(Path(args.right_json).read_text(encoding="utf-8"))
        result = compare_benchmark_summaries(
            left,
            right,
            left_label=args.left_label,
            right_label=args.right_label,
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Ошибка сравнения: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
