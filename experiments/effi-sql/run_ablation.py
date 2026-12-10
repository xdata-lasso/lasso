#!/usr/bin/env python3
"""Run a no-Lasso and a Lasso configuration on the same ids, then compare them."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from compare_runs import compare_runs  # noqa: E402
from pipeline.config import RESULTS_DIR  # noqa: E402
from pipeline.runner import run  # noqa: E402
from run_pipeline import build_parser  # noqa: E402


def main() -> None:
    parser = build_parser()
    parser.add_argument(
        "--without-mode",
        default="no_lasso",
        choices=["no_lasso", "real_repair"],
        help="Configuration without Lasso (default: no_lasso).",
    )
    parser.add_argument(
        "--with-mode",
        default="lasso_repair",
        choices=["lasso_check", "lasso_repair"],
        help="Configuration with Lasso (default: lasso_repair).",
    )
    parser.add_argument("--comparison-dir", default=None)
    args = parser.parse_args()

    base_name = args.run_name or f"ablation_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    run_dirs = {}
    for label, mode in (("without", args.without_mode), ("with", args.with_mode)):
        run_args = argparse.Namespace(**vars(args))
        run_args.mode = mode
        run_args.run_name = f"{base_name}_{label}"
        print(f"\n=== Running {label} configuration ({mode}) as {run_args.run_name} ===")
        run(run_args)
        run_dirs[label] = RESULTS_DIR / run_args.run_name

    comparison_dir = (
        Path(args.comparison_dir)
        if args.comparison_dir
        else RESULTS_DIR / "comparisons" / base_name
    )
    comparison = compare_runs(
        run_dirs["with"],
        run_dirs["without"],
        comparison_dir,
        label_with=args.with_mode,
        label_without=args.without_mode,
    )
    print(f"\nComparison written to {comparison['output_dir']}")


if __name__ == "__main__":
    main()
