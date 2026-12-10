#!/usr/bin/env python3
"""Measure Effi-SQL base queries against the locally loaded PostgreSQL databases."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from pipeline.config import DATA_PATH, RESULTS_DIR  # noqa: E402
from pipeline.verify import time_queries  # noqa: E402

COLUMNS = [
    "id",
    "db",
    "status",
    "base_time_recorded_ms",
    "base_time_measured_ms",
    "base_runs",
    "base_error",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=str(DATA_PATH))
    parser.add_argument("--output", default=str(RESULTS_DIR / "base_results.csv"))
    parser.add_argument("--runs", type=int, default=3, help="Timed EXPLAIN ANALYZE runs per query.")
    parser.add_argument("--timeout-seconds", type=int, default=300, help="Statement timeout per query.")
    parser.add_argument("--include-tpch", action="store_true", help="Include TPC-H records.")
    args = parser.parse_args()

    with open(args.input, "r", encoding="utf-8") as fh:
        records = json.load(fh)
    if not args.include_tpch:
        records = [r for r in records if r.get("db") != "tpch"]

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)

    rows_out = []
    for idx, record in enumerate(records, 1):
        db = record.get("db", "")
        base_sql = (record.get("base_sql") or "").strip()
        timing = time_queries(
            db,
            {"base": base_sql},
            n_runs=args.runs,
            timeout_ms=args.timeout_seconds * 1000,
        )["base"]
        measured = timing.get("median_ms")
        err = timing.get("error")
        row = {
            "id": record.get("id", ""),
            "db": db,
            "status": "ok" if err is None and measured is not None else "error",
            "base_time_recorded_ms": record.get("base_time", ""),
            "base_time_measured_ms": round(measured, 6) if measured is not None else "",
            "base_runs": len(timing.get("times_ms") or []),
            "base_error": err or "",
        }
        rows_out.append(row)
        print(f"[base] {idx:3d}/{len(records)} id={row['id']} db={db} status={row['status']}")

    with open(args.output, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows_out)

    errors = sum(1 for r in rows_out if r["status"] != "ok")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
