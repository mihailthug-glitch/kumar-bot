#!/usr/bin/env python3
"""Aggregate manual 0-2 ratings from a Kumar Russian benchmark CSV."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from kumar_core.benchmark_scoring import score_benchmark_rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Подсчёт оценок русскоязычного бенчмарка Кумара")
    parser.add_argument("csv_file", help="CSV-отчёт после заполнения пяти колонок оценок")
    parser.add_argument("--output", help="Необязательный путь для JSON-сводки")
    args = parser.parse_args()

    try:
        path = Path(args.csv_file)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        summary = score_benchmark_rows(rows)
    except (OSError, ValueError) as exc:
        print(f"Ошибка оценки: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
