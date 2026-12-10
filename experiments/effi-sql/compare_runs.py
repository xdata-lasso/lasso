#!/usr/bin/env python3
"""Compare a no-Lasso run with a Lasso run on the same Effi-SQL ids."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import statistics
from typing import Any, Dict, List, Optional


def _float(value: Any) -> Optional[float]:
    if value in (None, "", "None"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int:
    if value in (None, "", "None"):
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _geomean(values: List[float]) -> Optional[float]:
    positive = [v for v in values if v and v > 0]
    if not positive:
        return None
    return math.exp(sum(math.log(v) for v in positive) / len(positive))


def _median(values: List[float]) -> Optional[float]:
    return float(statistics.median(values)) if values else None


def load_run(run_dir: Path) -> Dict[str, Dict[str, Any]]:
    path = run_dir / "results.csv"
    if not path.exists():
        raise FileNotFoundError(f"Missing {path}")
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return {str(row["id"]): row for row in rows}


def _method_metrics(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(rows)
    verified = sum(1 for r in rows if _int(r.get("verified")))
    timed = sum(1 for r in rows if _int(r.get("timed")))
    speed_base = [v for r in rows if (v := _float(r.get("measured_speedup_vs_base"))) is not None]
    attempts = sum(_int(r.get("attempts_used")) for r in rows)
    tokens = sum(_int(r.get("total_tokens")) for r in rows)
    prompt_tokens = sum(_int(r.get("prompt_tokens")) for r in rows)
    candidates_tokens = sum(_int(r.get("candidates_tokens")) for r in rows)
    thoughts_tokens = sum(_int(r.get("thoughts_tokens")) for r in rows)
    llm_calls = sum(_int(r.get("llm_calls")) for r in rows)
    latency = sum(_float(r.get("llm_latency_s")) or 0.0 for r in rows)
    return {
        "n": n,
        "verified": verified,
        "timed": timed,
        "verified_rate": round(verified / n, 4) if n else 0.0,
        "timed_rate": round(timed / n, 4) if n else 0.0,
        "median_speedup_vs_base": _median(speed_base),
        "geomean_speedup_vs_base": _geomean(speed_base),
        "total_attempts": attempts,
        "mean_attempts": round(attempts / n, 3) if n else 0.0,
        "total_tokens": tokens,
        "mean_tokens_per_query": round(tokens / n, 1) if n else 0.0,
        "total_prompt_tokens": prompt_tokens,
        "total_candidates_tokens": candidates_tokens,
        "total_thoughts_tokens": thoughts_tokens,
        "total_llm_calls": llm_calls,
        "mean_llm_calls_per_query": round(llm_calls / n, 3) if n else 0.0,
        "total_llm_latency_s": round(latency, 3),
    }


def compare_runs(
    with_dir: Path,
    without_dir: Path,
    output_dir: Optional[Path] = None,
    label_with: str = "with_lasso",
    label_without: str = "without_lasso",
) -> Dict[str, Any]:
    with_rows = load_run(with_dir)
    without_rows = load_run(without_dir)
    common_ids = sorted(set(with_rows) & set(without_rows), key=lambda x: int(x) if x.isdigit() else x)

    with_common = [with_rows[i] for i in common_ids]
    without_common = [without_rows[i] for i in common_ids]

    with_metrics = _method_metrics(with_common)
    without_metrics = _method_metrics(without_common)

    paired_rows: List[Dict[str, Any]] = []
    both_verified = only_with = only_without = neither = 0
    speed_ratios: List[float] = []
    wins = losses = ties = 0
    recovered_ids: List[str] = []
    regressed_ids: List[str] = []
    for qid in common_ids:
        wr = with_rows[qid]
        wor = without_rows[qid]
        wv = bool(_int(wr.get("verified")))
        wov = bool(_int(wor.get("verified")))
        if wv and wov:
            both_verified += 1
        elif wv and not wov:
            only_with += 1
            recovered_ids.append(qid)
        elif wov and not wv:
            only_without += 1
            regressed_ids.append(qid)
        else:
            neither += 1

        wt = _float(wr.get("pred_time_ms"))
        wot = _float(wor.get("pred_time_ms"))
        ratio = (wot / wt) if wt and wot else None
        if ratio is not None:
            speed_ratios.append(ratio)
            if ratio > 1.000001:
                wins += 1
            elif ratio < 0.999999:
                losses += 1
            else:
                ties += 1

        paired_rows.append(
            {
                "id": qid,
                "db": wr.get("db") or wor.get("db"),
                "status_with": wr.get("status"),
                "status_without": wor.get("status"),
                "verified_with": int(wv),
                "verified_without": int(wov),
                "source_with": wr.get("verification_source", ""),
                "attempts_with": _int(wr.get("attempts_used")),
                "attempts_without": _int(wor.get("attempts_used")),
                "tokens_with": _int(wr.get("total_tokens")),
                "tokens_without": _int(wor.get("total_tokens")),
                "llm_calls_with": _int(wr.get("llm_calls")),
                "llm_calls_without": _int(wor.get("llm_calls")),
                "pred_ms_with": wt,
                "pred_ms_without": wot,
                "speedup_base_with": _float(wr.get("measured_speedup_vs_base")),
                "speedup_base_without": _float(wor.get("measured_speedup_vs_base")),
                "speed_ratio_with_vs_without": ratio,
                "recovered_by_lasso": int(wv and not wov),
                "regressed_with_lasso": int(wov and not wv),
            }
        )

    token_delta = with_metrics["total_tokens"] - without_metrics["total_tokens"]
    attempt_delta = with_metrics["total_attempts"] - without_metrics["total_attempts"]
    call_delta = with_metrics["total_llm_calls"] - without_metrics["total_llm_calls"]

    comparison = {
        "with_run": str(with_dir),
        "without_run": str(without_dir),
        "label_with": label_with,
        "label_without": label_without,
        "n_common": len(common_ids),
        "n_with": len(with_rows),
        "n_without": len(without_rows),
        "methods": {
            label_without: without_metrics,
            label_with: with_metrics,
        },
        "paired_verification": {
            "both_verified": both_verified,
            "only_with_lasso": only_with,
            "only_without_lasso": only_without,
            "neither": neither,
            "accuracy_gain_pp": round((with_metrics["verified"] - without_metrics["verified"]) / len(common_ids) * 100, 2)
            if common_ids
            else 0.0,
            "recovered_ids": recovered_ids,
            "regressed_ids": regressed_ids,
        },
        "paired_speed_on_common_timed": {
            "n": len(speed_ratios),
            "median_ratio_with_vs_without": _median(speed_ratios),
            "geomean_ratio_with_vs_without": _geomean(speed_ratios),
            "wins_with": wins,
            "losses_with": losses,
            "ties": ties,
        },
        "cost_delta_with_minus_without": {
            "total_attempts": attempt_delta,
            "total_llm_calls": call_delta,
            "total_tokens": token_delta,
            "prompt_tokens": with_metrics["total_prompt_tokens"] - without_metrics["total_prompt_tokens"],
            "candidates_tokens": with_metrics["total_candidates_tokens"] - without_metrics["total_candidates_tokens"],
            "thoughts_tokens": with_metrics["total_thoughts_tokens"] - without_metrics["total_thoughts_tokens"],
            "total_llm_latency_s": round(with_metrics["total_llm_latency_s"] - without_metrics["total_llm_latency_s"], 3),
            "extra_tokens_per_extra_verified": round(token_delta / only_with, 1) if only_with else None,
            "extra_attempts_per_extra_verified": round(attempt_delta / only_with, 2) if only_with else None,
        },
        "per_query": paired_rows,
    }

    if output_dir is None:
        output_dir = with_dir.parent / "comparisons" / f"{with_dir.name}__vs__{without_dir.name}"
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")

    fieldnames = [
        "id",
        "db",
        "status_with",
        "status_without",
        "verified_with",
        "verified_without",
        "source_with",
        "attempts_with",
        "attempts_without",
        "tokens_with",
        "tokens_without",
        "llm_calls_with",
        "llm_calls_without",
        "pred_ms_with",
        "pred_ms_without",
        "speedup_base_with",
        "speedup_base_without",
        "speed_ratio_with_vs_without",
        "recovered_by_lasso",
        "regressed_with_lasso",
    ]
    with (output_dir / "comparison.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(paired_rows)

    md_text = _markdown(comparison, label_with, label_without)
    (output_dir / "comparison.md").write_text(md_text, encoding="utf-8")
    (output_dir / "comparison.txt").write_text(md_text, encoding="utf-8")
    comparison["output_dir"] = str(output_dir)
    return comparison


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _markdown(comparison: Dict[str, Any], label_with: str, label_without: str) -> str:
    w = comparison["methods"][label_with]
    wo = comparison["methods"][label_without]
    pv = comparison["paired_verification"]
    ps = comparison["paired_speed_on_common_timed"]
    cd = comparison["cost_delta_with_minus_without"]
    error_rate_wo = 1.0 - wo["verified_rate"] if wo["n"] else 0.0
    error_rate_w = 1.0 - w["verified_rate"] if w["n"] else 0.0
    error_rate_delta_pp = (error_rate_w - error_rate_wo) * 100

    lines = [
        "# Effi-SQL: with vs. without Lasso",
        "",
        f"- With Lasso: `{comparison['with_run']}`",
        f"- Without Lasso: `{comparison['without_run']}`",
        f"- Common queries: {comparison['n_common']}",
        "",
        "## Headline Metrics",
        "",
        "| Metric | Without Lasso | With Lasso | Delta |",
        "| :--- | ---: | ---: | ---: |",
        f"| Semantic Equivalence (Verified) | {wo['verified']}/{wo['n']} ({wo['verified_rate']:.1%}) | {w['verified']}/{w['n']} ({w['verified_rate']:.1%}) | {pv['accuracy_gain_pp']:+.2f} pp |",
        f"| Error Rate (Non-Equivalent) | {wo['n'] - wo['verified']}/{wo['n']} ({error_rate_wo:.1%}) | {w['n'] - w['verified']}/{w['n']} ({error_rate_w:.1%}) | {error_rate_delta_pp:+.2f} pp |",
        f"| Successfully Timed | {wo['timed']} | {w['timed']} | {w['timed'] - wo['timed']:+d} |",
        f"| Median speedup vs base | {_fmt(wo['median_speedup_vs_base'])}x | {_fmt(w['median_speedup_vs_base'])}x | - |",
        f"| Geomean speedup vs base | {_fmt(wo['geomean_speedup_vs_base'])}x | {_fmt(w['geomean_speedup_vs_base'])}x | - |",
        f"| Mean attempts/query | {wo['mean_attempts']} | {w['mean_attempts']} | {cd['total_attempts']:+d} total |",
        f"| Mean tokens/query | {wo['mean_tokens_per_query']:.0f} | {w['mean_tokens_per_query']:.0f} | {cd['total_tokens']:+,} total |",
        f"| Mean LLM calls/query | {wo['mean_llm_calls_per_query']} | {w['mean_llm_calls_per_query']} | {cd['total_llm_calls']:+d} total |",
        "",
        "## Paired verification",
        "",
        "| Outcome | Count |",
        "| :--- | ---: |",
        f"| Both verified | {pv['both_verified']} |",
        f"| Only with Lasso | {pv['only_with_lasso']} |",
        f"| Only without Lasso | {pv['only_without_lasso']} |",
        f"| Neither | {pv['neither']} |",
        "",
    ]
    if pv["recovered_ids"]:
        lines.append(f"Recovered by Lasso: {', '.join(pv['recovered_ids'])}")
        lines.append("")
    if pv["regressed_ids"]:
        lines.append(f"Regressed with Lasso: {', '.join(pv['regressed_ids'])}")
        lines.append("")

    lines += [
        "## Paired speed (queries timed in both runs)",
        "",
        f"- n = {ps['n']}, median ratio (without/with) = {_fmt(ps['median_ratio_with_vs_without'])}x, "
        f"geomean = {_fmt(ps['geomean_ratio_with_vs_without'])}x",
        f"- With-Lasso wins / losses / ties: {ps['wins_with']} / {ps['losses_with']} / {ps['ties']}",
        "",
        "## Extra cost of the Lasso run",
        "",
        f"- Extra attempts: {cd['total_attempts']:+d}",
        f"- Extra LLM calls: {cd['total_llm_calls']:+d}",
        f"- Extra tokens: {cd['total_tokens']:+,} "
        f"(prompt {cd['prompt_tokens']:+,}, candidates {cd['candidates_tokens']:+,}, thoughts {cd['thoughts_tokens']:+,})",
        f"- Extra LLM latency: {cd['total_llm_latency_s']:+.1f}s",
        f"- Extra tokens per extra verified query: {_fmt(cd['extra_tokens_per_extra_verified'], 1)}",
        f"- Extra attempts per extra verified query: {_fmt(cd['extra_attempts_per_extra_verified'], 2)}",
        "",
        "## Per-query details",
        "",
        "See `comparison.csv` for every query and both runs.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare a no-Lasso run with a Lasso run.")
    parser.add_argument("--with-lasso", required=True, help="Run directory containing results.csv.")
    parser.add_argument("--without-lasso", required=True, help="Run directory containing results.csv.")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--label-with", default="with_lasso")
    parser.add_argument("--label-without", default="without_lasso")
    args = parser.parse_args()
    comparison = compare_runs(
        Path(args.with_lasso),
        Path(args.without_lasso),
        Path(args.output_dir) if args.output_dir else None,
        args.label_with,
        args.label_without,
    )
    print(
        json.dumps(
            {
                "output_dir": comparison["output_dir"],
                "n_common": comparison["n_common"],
                "without": comparison["methods"][args.label_without],
                "with": comparison["methods"][args.label_with],
                "paired_verification": comparison["paired_verification"],
                "paired_speed": comparison["paired_speed_on_common_timed"],
                "cost_delta": comparison["cost_delta_with_minus_without"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
