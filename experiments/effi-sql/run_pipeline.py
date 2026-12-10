#!/usr/bin/env python3
"""CLI for the Effi-SQL x Lasso semantic-equivalence + timing pipeline."""

from __future__ import annotations

import argparse
import logging
import os
import sys

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from pipeline.config import (  # noqa: E402
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_THINKING,
)
from pipeline.runner import run  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Gemini SQL optimization -> real-DB check -> PGlite Lasso tests -> timing (with optional repair)."
    )
    parser.add_argument(
        "--mode",
        choices=[
            "no_lasso",
            "real_repair",
            "lasso_check",
            "lasso_repair",
            "baseline",
            "repair",
        ],
        default="lasso_repair",
        help=(
            "no_lasso: real-DB check only; real_repair: real-DB feedback repair; "
            "lasso_check: real-DB + Lasso, no repair; lasso_repair: real-DB + Lasso + repair. "
            "baseline/repair are aliases for lasso_check/lasso_repair."
        ),
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model (default: %(default)s).")
    parser.add_argument(
        "--thinking",
        default=DEFAULT_THINKING,
        choices=["NONE", "LOW", "MEDIUM", "HIGH"],
        help="Gemini thinking level (default: %(default)s).",
    )
    parser.add_argument(
        "--max-repair-rounds",
        type=int,
        default=5,
        help="Repair attempts after the initial prediction (default: 5, so up to 6 candidates).",
    )
    parser.add_argument("--max-output-tokens", type=int, default=DEFAULT_MAX_OUTPUT_TOKENS)
    parser.add_argument("--api-key", default=None, help="Gemini API key (defaults to GEMINI_API_KEY / GOOGLE_API_KEY).")
    parser.add_argument("--run-name", default=None)
    parser.add_argument("--db", default=None, help="Comma-separated database filter.")
    parser.add_argument("--ids", default=None, help="Comma-separated Effi-SQL ids.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--include-tpch", action="store_true", help="Include TPC-H records (requires data).")
    parser.add_argument("--workers", type=int, default=1, help="Parallel workers for LLM + verification phase.")
    parser.add_argument("--n-runs", type=int, default=3, help="Timed runs after warm-up (default: 3).")
    parser.add_argument("--timeout-ms", type=int, default=300000, help="PostgreSQL statement timeout for timing.")
    parser.add_argument("--refresh-ddl", action="store_true", help="Re-dump and consolidate database schemas.")
    parser.add_argument("--refresh-lasso", action="store_true", help="Regenerate cached Lasso suites.")
    return parser


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    args = build_parser().parse_args()
    try:
        summary = run(args)
    except KeyboardInterrupt:
        logging.getLogger("effi_sql_pipeline").warning("Interrupted.")
        raise SystemExit(130)
    print("\nSummary:")
    for key in (
        "n_records",
        "verified",
        "timed",
        "verified_rate",
        "timed_rate",
        "median_speedup_vs_base",
        "geomean_speedup_vs_base",
        "initial_verified",
        "repaired_verified",
        "mean_attempts",
        "mean_tokens_per_query",
    ):
        print(f"  {key}: {summary.get(key)}")


if __name__ == "__main__":
    main()
