from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import statistics
import subprocess
import time
from typing import Any, Dict, List, Optional

from .config import (
    DATA_PATH,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_THINKING,
    REPO_ROOT,
    RESULTS_DIR,
)
from .ddl import dump_schema
from .lasso import lasso_sql, verify_with_lasso
from .llm import GeminiClient
from .prompts import (
    build_initial_prompt,
    build_repair_prompt,
    extract_sql,
    format_lasso_feedback,
    format_plan,
    format_real_db_feedback,
    format_static_feedback,
)
from .verify import real_db_check, time_queries

logger = logging.getLogger("effi_sql_pipeline")

MODE_ALIASES = {
    "baseline": "lasso_check",
    "repair": "lasso_repair",
}
VALID_MODES = ("no_lasso", "real_repair", "lasso_check", "lasso_repair")


def normalize_mode(mode: str) -> str:
    return MODE_ALIASES.get(mode, mode)


@dataclass
class RunContext:
    mode: str
    use_lasso: bool
    repair_enabled: bool
    model: str
    thinking: str
    max_rounds: int
    max_output_tokens: int
    refresh_lasso: bool
    client: GeminiClient
    ddl: Dict[str, tuple[str, str]] = field(default_factory=dict)


def _git_commit() -> Optional[str]:
    try:
        return (
            subprocess.run(
                ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
            or None
        )
    except Exception:
        return None


def _sanitize(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _norm_sql(sql: str) -> str:
    text = re.sub(r"--.*?$", "", sql or "", flags=re.MULTILINE)
    return " ".join(text.strip().rstrip(";").lower().split())


def _summarize_real(real: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "status": real.get("status"),
        "reason": real.get("reason"),
        "error_message": real.get("error_message"),
        "base_sql_result": real.get("base_sql_result"),
        "base_total_rows": real.get("base_total_rows", 0),
        "prediction_sql_result": real.get("prediction_sql_result"),
        "prediction_total_rows": real.get("prediction_total_rows", 0),
    }


def _summarize_lasso(lasso: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "status": lasso.get("status"),
        "datasets": lasso.get("datasets", 0),
        "eq": lasso.get("eq", 0),
        "num_failures": len(lasso.get("failures", []) or []),
        "failures": lasso.get("failures", []),
        "infra_errors": lasso.get("infra_errors", []),
        "base_gen_error": lasso.get("base_gen_error"),
        "pred_gen_error": lasso.get("pred_gen_error"),
        "tableless": lasso.get("tableless", False),
    }


def _attempt_status(attempt: Dict[str, Any]) -> str:
    if attempt.get("verified"):
        return "VERIFIED"
    if attempt.get("static_error"):
        return "INVALID"
    if attempt.get("llm_error"):
        return "LLM_ERROR"

    real = attempt.get("real_db") or {}
    real_status = real.get("status")
    if real_status and real_status != "EQ_EXEC":
        if real_status in ("ERROR_SYNTAX", "ERROR_QUERY_EXECUTION"):
            return "INVALID"
        if real_status == "ERROR_CONNECTION":
            return "INFRA_ERROR"
        return "REFUTED"

    lasso = attempt.get("lasso") or {}
    lasso_status = lasso.get("status")
    if lasso_status == "REFUTED":
        return "REFUTED"
    if lasso_status == "VERIFIED":
        return "VERIFIED"
    if lasso_status == "INFRA_ERROR":
        return "INFRA_ERROR"
    return "UNVERIFIED"


def process_record(record: Dict[str, Any], ctx: RunContext) -> Dict[str, Any]:
    db = record["db"]
    record_id = record["id"]
    base_sql = record.get("base_sql", "")
    real_ddl, ddl_lasso = ctx.ddl[db]
    plan_text = format_plan(record.get("base_explain_analyze"))
    initial_prompt = build_initial_prompt(real_ddl, base_sql, plan_text)
    base_lasso = lasso_sql(base_sql)

    base_suite = None
    base_rows_cache: Dict[str, Any] = {}
    attempts: List[Dict[str, Any]] = []
    previous_sql: Optional[str] = None
    feedback: Optional[str] = None
    total_usage = {
        "llm_calls": 0,
        "cached_calls": 0,
        "prompt_tokens": 0,
        "candidates_tokens": 0,
        "thoughts_tokens": 0,
        "total_tokens": 0,
        "llm_latency_s": 0.0,
    }

    for round_idx in range(ctx.max_rounds + 1):
        attempt_no = round_idx + 1
        if round_idx == 0:
            prompt = initial_prompt
        else:
            prompt = build_repair_prompt(
                real_ddl, base_sql, previous_sql, feedback or "", attempt_no
            )

        try:
            llm = ctx.client.generate(
                prompt=prompt,
                model=ctx.model,
                thinking=ctx.thinking,
                max_output_tokens=ctx.max_output_tokens,
            )
        except Exception as exc:
            attempts.append(
                {
                    "attempt": attempt_no,
                    "prompt_sha256": _sha256(prompt),
                    "raw_response": "",
                    "sql": None,
                    "static_error": None,
                    "llm_error": f"{type(exc).__name__}: {exc}",
                    "verified": False,
                    "real_db": None,
                    "lasso": None,
                    "llm": None,
                }
            )
            break

        total_usage["llm_calls"] += 1 if not llm.get("cached") else 0
        total_usage["cached_calls"] += 1 if llm.get("cached") else 0
        usage = llm.get("usage", {}) or {}
        for key in ("prompt_tokens", "candidates_tokens", "thoughts_tokens", "total_tokens"):
            total_usage[key] += int(usage.get(key, 0) or 0)
        total_usage["llm_latency_s"] += float(llm.get("latency_s", 0.0) or 0.0)

        sql, static_error = extract_sql(llm.get("text", ""))
        attempt: Dict[str, Any] = {
            "attempt": attempt_no,
            "prompt_sha256": _sha256(prompt),
            "raw_response": (llm.get("text") or "")[:20000],
            "sql": sql,
            "static_error": static_error,
            "verified": False,
            "verification_source": None,
            "real_db": None,
            "lasso": None,
            "no_rewrite": bool(sql and _norm_sql(sql) == _norm_sql(base_sql)),
            "llm": {
                "model": llm.get("model"),
                "thinking": ctx.thinking,
                "cached": llm.get("cached", False),
                "finish_reason": llm.get("finish_reason"),
                "usage": usage,
                "latency_s": llm.get("latency_s"),
            },
        }

        if static_error:
            attempt["final_status"] = "INVALID"
            feedback = format_static_feedback(llm.get("text", ""), static_error)
            previous_sql = sql or llm.get("text", "")
            attempts.append(attempt)
            continue

        if attempt["no_rewrite"]:
            attempt["final_status"] = "REFUTED"
            feedback = (
                "### Optimization rejected: No change detected\n"
                "Your proposed SQL query is identical to the original slow query that needs optimization.\n"
                "Please rewrite the query to optimize it and make it execute faster on PostgreSQL, "
                "while strictly preserving its semantics."
            )
            previous_sql = sql
            attempts.append(attempt)
            continue

        # 1. Real database check against base_sql (cached once per record).
        real = real_db_check(db, base_sql, sql, base_rows_cache=base_rows_cache)
        attempt["real_db"] = _summarize_real(real)
        if real.get("status") != "EQ_EXEC":
            if real.get("status") == "ERROR_CONNECTION":
                attempt["final_status"] = "INFRA_ERROR"
                attempts.append(attempt)
                break
            attempt["final_status"] = (
                "INVALID"
                if real.get("status") in ("ERROR_SYNTAX", "ERROR_QUERY_EXECUTION")
                else "REFUTED"
            )
            feedback = format_real_db_feedback(real)
            previous_sql = sql
            attempts.append(attempt)
            continue

        if not ctx.use_lasso:
            attempt["verified"] = True
            attempt["verification_source"] = "real_db"
            attempt["final_status"] = "VERIFIED"
            attempts.append(attempt)
            break

        # 2. Lazy two-way Lasso verification on in-memory PGlite.
        prediction_lasso = lasso_sql(sql)
        lasso, base_suite, _ = verify_with_lasso(
            db=db,
            ddl_lasso=ddl_lasso,
            base_lasso=base_lasso,
            prediction_lasso=prediction_lasso,
            base_suite=base_suite,
            refresh=ctx.refresh_lasso,
        )
        attempt["lasso"] = _summarize_lasso(lasso)

        if lasso.get("status") == "VERIFIED":
            attempt["verified"] = True
            attempt["verification_source"] = "real_db+lasso"
            attempt["final_status"] = "VERIFIED"
            attempts.append(attempt)
            break

        # If real_db matched EQ_EXEC and Lasso produced 0 counterexamples (only infra errors),
        # never enter an empty-feedback repair loop; fall back cleanly to real_db verification.
        if lasso.get("status") == "INFRA_ERROR" and not lasso.get("failures"):
            attempt["verified"] = True
            attempt["verification_source"] = "real_db"
            attempt["final_status"] = "VERIFIED"
            attempts.append(attempt)
            break

        attempt["final_status"] = _attempt_status(attempt)
        feedback = format_lasso_feedback(lasso)
        previous_sql = sql
        attempts.append(attempt)

    final_attempt = attempts[-1] if attempts else {}
    final_status = final_attempt.get("final_status") or _attempt_status(final_attempt)
    verified = final_status == "VERIFIED"
    pred_sql = final_attempt.get("sql") if verified else None

    return {
        "id": record_id,
        "db": db,
        "difficulty": record.get("difficulty"),
        "mode": ctx.mode,
        "model": ctx.model,
        "thinking": ctx.thinking,
        "base_sql": base_sql,
        "recorded_base_ms": record.get("base_time"),
        "attempts_used": len(attempts),
        "final_status": final_status,
        "verified": verified,
        "verification_source": final_attempt.get("verification_source") if verified else None,
        "use_lasso": ctx.use_lasso,
        "repair_enabled": ctx.repair_enabled,
        "pred_sql": pred_sql,
        "no_rewrite": bool(final_attempt.get("no_rewrite")),
        "attempts": attempts,
        "totals": total_usage,
        "timing": None,
        "timed": False,
    }


def _fmt_float(value: Optional[float], digits: int = 3) -> str:
    if value is None:
        return ""
    return f"{value:.{digits}f}"


def _geomean(values: List[float]) -> Optional[float]:
    positive = [v for v in values if v and v > 0]
    if not positive:
        return None
    return math.exp(sum(math.log(v) for v in positive) / len(positive))


def _median(values: List[float]) -> Optional[float]:
    return float(statistics.median(values)) if values else None


def _write_csv(path: Path, results: List[Dict[str, Any]]) -> None:
    columns = [
        "id",
        "db",
        "difficulty",
        "mode",
        "status",
        "verified",
        "verification_source",
        "use_lasso",
        "repair_enabled",
        "timed",
        "no_rewrite",
        "attempts_used",
        "final_sql",
        "real_db_status",
        "real_db_reason",
        "lasso_datasets",
        "lasso_eq",
        "lasso_failures",
        "lasso_infra_errors",
        "first_lasso_failure_strategy",
        "first_lasso_failure_reason",
        "recorded_base_ms",
        "pred_time_ms",
        "base_time_ms",
        "measured_speedup_vs_base",
        "real_db_match",
        "llm_calls",
        "prompt_tokens",
        "candidates_tokens",
        "thoughts_tokens",
        "total_tokens",
        "llm_latency_s",
        "error",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for result in results:
            attempts = result.get("attempts") or []
            last = attempts[-1] if attempts else {}
            real = last.get("real_db") or {}
            lasso = last.get("lasso") or {}
            failures = lasso.get("failures") or []
            timing = result.get("timing") or {}
            pred_med = (timing.get("pred") or {}).get("median_ms")
            base_med = (timing.get("base") or {}).get("median_ms")
            speed_base = base_med / pred_med if base_med and pred_med else None
            timing_error = (timing.get("pred") or {}).get("error")
            error = (
                last.get("static_error")
                or real.get("error_message")
                or (failures[0].get("error_message") if failures else None)
                or timing_error
                or ""
            )
            writer.writerow(
                {
                    "id": result["id"],
                    "db": result["db"],
                    "difficulty": result.get("difficulty", ""),
                    "mode": result.get("mode", ""),
                    "status": result.get("final_status", ""),
                    "verified": int(bool(result.get("verified"))),
                    "verification_source": result.get("verification_source") or "",
                    "use_lasso": int(bool(result.get("use_lasso"))),
                    "repair_enabled": int(bool(result.get("repair_enabled"))),
                    "timed": int(bool(result.get("timed"))),
                    "no_rewrite": int(bool(result.get("no_rewrite"))),
                    "attempts_used": result.get("attempts_used", 0),
                    "final_sql": result.get("pred_sql") or last.get("sql") or "",
                    "real_db_status": real.get("status", ""),
                    "real_db_reason": real.get("reason", ""),
                    "lasso_datasets": lasso.get("datasets", ""),
                    "lasso_eq": lasso.get("eq", ""),
                    "lasso_failures": len(failures) if lasso else "",
                    "lasso_infra_errors": len(lasso.get("infra_errors", [])) if lasso else "",
                    "first_lasso_failure_strategy": failures[0].get("strategy_name", "") if failures else "",
                    "first_lasso_failure_reason": failures[0].get("reason", "") if failures else "",
                    "recorded_base_ms": result.get("recorded_base_ms", ""),
                    "pred_time_ms": _fmt_float(pred_med),
                    "base_time_ms": _fmt_float(base_med),
                    "measured_speedup_vs_base": _fmt_float(speed_base),
                    "real_db_match": int(real.get("status") == "EQ_EXEC"),
                    "llm_calls": result.get("totals", {}).get("llm_calls", 0),
                    "prompt_tokens": result.get("totals", {}).get("prompt_tokens", 0),
                    "candidates_tokens": result.get("totals", {}).get("candidates_tokens", 0),
                    "thoughts_tokens": result.get("totals", {}).get("thoughts_tokens", 0),
                    "total_tokens": result.get("totals", {}).get("total_tokens", 0),
                    "llm_latency_s": _fmt_float(result.get("totals", {}).get("llm_latency_s")),
                    "error": error,
                }
            )


def _write_summary(path: Path, results: List[Dict[str, Any]], args: Any, run_name: str) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    per_db: Dict[str, Dict[str, int]] = {}
    speed_base: List[float] = []
    attempts_dist: Dict[str, int] = {}
    totals = {
        "llm_calls": 0,
        "cached_calls": 0,
        "prompt_tokens": 0,
        "candidates_tokens": 0,
        "thoughts_tokens": 0,
        "total_tokens": 0,
        "llm_latency_s": 0.0,
    }
    lasso_datasets_total = 0
    lasso_failures_total = 0
    lasso_infra_errors_total = 0

    for result in results:
        status = result.get("final_status", "UNKNOWN")
        counts[status] = counts.get(status, 0) + 1
        db_stats = per_db.setdefault(result["db"], {"total": 0, "verified": 0, "timed": 0})
        db_stats["total"] += 1
        if result.get("verified"):
            db_stats["verified"] += 1
        if result.get("timed"):
            db_stats["timed"] += 1
            timing = result.get("timing") or {}
            pred = (timing.get("pred") or {}).get("median_ms")
            base = (timing.get("base") or {}).get("median_ms")
            if pred and base:
                speed_base.append(base / pred)
        attempts_key = str(result.get("attempts_used", 0))
        attempts_dist[attempts_key] = attempts_dist.get(attempts_key, 0) + 1

        result_totals = result.get("totals") or {}
        for key in totals:
            totals[key] += result_totals.get(key, 0) or 0
        for attempt in result.get("attempts", []) or []:
            lasso = attempt.get("lasso") or {}
            lasso_datasets_total += int(lasso.get("datasets", 0) or 0)
            lasso_failures_total += len(lasso.get("failures", []) or [])
            lasso_infra_errors_total += len(lasso.get("infra_errors", []) or [])

    total = len(results)
    verified = sum(1 for r in results if r.get("verified"))
    timed = sum(1 for r in results if r.get("timed"))
    verified_real_db_only = sum(
        1 for r in results if r.get("verified") and r.get("verification_source") == "real_db"
    )
    verified_with_lasso = sum(
        1 for r in results if r.get("verified") and r.get("verification_source") == "real_db+lasso"
    )
    total_attempts = sum(r.get("attempts_used", 0) for r in results)
    initial_verified = sum(
        1
        for r in results
        if r.get("verified") and (r.get("attempts") or [{}])[0].get("verified")
    )
    repaired_verified = sum(
        1 for r in results if r.get("verified") and r.get("attempts_used", 0) > 1
    )
    med_speed = _median(speed_base)
    geo_speed = _geomean(speed_base)

    summary = {
        "run_name": run_name,
        "mode": args.mode,
        "model": args.model,
        "thinking": args.thinking,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "n_records": total,
        "counts": counts,
        "verified": verified,
        "timed": timed,
        "verified_rate": round(verified / total, 4) if total else 0.0,
        "timed_rate": round(timed / total, 4) if total else 0.0,
        "verified_real_db_only": verified_real_db_only,
        "verified_with_lasso": verified_with_lasso,
        "verification_sources": {
            "real_db": verified_real_db_only,
            "real_db+lasso": verified_with_lasso,
        },
        "median_speedup_vs_base": round(med_speed, 4) if med_speed is not None else None,
        "geomean_speedup_vs_base": round(geo_speed, 4) if geo_speed is not None else None,
        "initial_verified": initial_verified,
        "repaired_verified": repaired_verified,
        "mean_attempts": round(total_attempts / total, 3) if total else 0.0,
        "total_attempts": total_attempts,
        "attempts_distribution": attempts_dist,
        "total_llm_calls": totals["llm_calls"],
        "total_cached_calls": totals["cached_calls"],
        "total_prompt_tokens": totals["prompt_tokens"],
        "total_candidates_tokens": totals["candidates_tokens"],
        "total_thoughts_tokens": totals["thoughts_tokens"],
        "total_tokens": totals["total_tokens"],
        "total_llm_latency_s": round(totals["llm_latency_s"], 3),
        "mean_tokens_per_query": round(totals["total_tokens"] / total, 1) if total else 0.0,
        "mean_llm_calls_per_query": round(totals["llm_calls"] / total, 3) if total else 0.0,
        "lasso_datasets_checked_total": lasso_datasets_total,
        "lasso_failures_total": lasso_failures_total,
        "lasso_infra_errors_total": lasso_infra_errors_total,
        "no_rewrite_count": sum(1 for r in results if r.get("no_rewrite")),
        "per_db": per_db,
    }
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def load_records(args: Any) -> List[Dict[str, Any]]:
    with open(DATA_PATH, encoding="utf-8") as fh:
        records = json.load(fh)
    if args.db:
        wanted = {x.strip() for x in args.db.split(",") if x.strip()}
        records = [r for r in records if r["db"] in wanted]
    if not args.include_tpch:
        records = [r for r in records if r["db"] != "tpch"]
    if args.ids:
        wanted_ids = {int(x.strip()) for x in args.ids.split(",") if x.strip()}
        records = [r for r in records if int(r["id"]) in wanted_ids]
    if args.limit:
        records = records[: args.limit]
    return records


def run(args: Any) -> Dict[str, Any]:
    args.mode = normalize_mode(args.mode)
    if args.mode not in VALID_MODES:
        raise ValueError(f"Unknown mode: {args.mode}")
    run_name = args.run_name or _sanitize(
        f"{args.mode}_{args.model}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    )
    output_dir = RESULTS_DIR / run_name
    output_dir.mkdir(parents=True, exist_ok=True)
    records_path = output_dir / "records.jsonl"
    if records_path.exists():
        raise FileExistsError(f"{records_path} already exists. Use a different --run-name.")

    records = load_records(args)
    if not records:
        raise RuntimeError("No records selected.")

    workers = max(1, int(getattr(args, "workers", 1) or 1))
    logger.info(
        "Run %s: %d records, mode=%s, model=%s, thinking=%s, workers=%d",
        run_name,
        len(records),
        args.mode,
        args.model,
        args.thinking,
        workers,
    )

    ddl: Dict[str, tuple[str, str]] = {}
    for db in sorted({r["db"] for r in records}):
        logger.info("Preparing DDL for %s", db)
        ddl[db] = dump_schema(db, refresh=args.refresh_ddl)

    client = GeminiClient(api_key=args.api_key)
    max_rounds = 0 if args.mode in ("no_lasso", "lasso_check") else int(args.max_repair_rounds)
    use_lasso = args.mode in ("lasso_check", "lasso_repair")
    repair_enabled = args.mode in ("real_repair", "lasso_repair")
    ctx = RunContext(
        mode=args.mode,
        use_lasso=use_lasso,
        repair_enabled=repair_enabled,
        model=args.model,
        thinking=args.thinking,
        max_rounds=max_rounds,
        max_output_tokens=args.max_output_tokens,
        refresh_lasso=args.refresh_lasso,
        client=client,
        ddl=ddl,
    )

    results: List[Dict[str, Any]] = []
    if workers == 1:
        with records_path.open("w", encoding="utf-8") as fh:
            for idx, record in enumerate(records, start=1):
                logger.info(
                    "[%d/%d] id=%s db=%s (%s)",
                    idx,
                    len(records),
                    record["id"],
                    record["db"],
                    record.get("difficulty", ""),
                )
                started = time.time()
                result = process_record(record, ctx)
                logger.info(
                    "  -> %s verified=%s attempts=%d (%.1fs)",
                    result["final_status"],
                    result["verified"],
                    result["attempts_used"],
                    time.time() - started,
                )
                fh.write(json.dumps(result, default=str) + "\n")
                fh.flush()
                results.append(result)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda r: process_record(r, ctx), records))
        with records_path.open("w", encoding="utf-8") as fh:
            for result in results:
                fh.write(json.dumps(result, default=str) + "\n")

    # Timing phase runs strictly sequentially so runtime measurements have zero contention.
    logger.info("Timing verified predictions against base_sql")
    for idx, result in enumerate(results, start=1):
        if not result.get("verified") or not result.get("pred_sql"):
            continue
        logger.info("[timer %d] id=%s db=%s", idx, result["id"], result["db"])
        timing = time_queries(
            result["db"],
            {
                "pred": result["pred_sql"],
                "base": result["base_sql"],
            },
            n_runs=args.n_runs,
            timeout_ms=args.timeout_ms,
        )
        result["timing"] = timing
        result["timed"] = bool((timing.get("pred") or {}).get("median_ms"))

    with records_path.open("w", encoding="utf-8") as fh:
        for result in results:
            fh.write(json.dumps(result, default=str) + "\n")

    _write_csv(output_dir / "results.csv", results)
    summary = _write_summary(output_dir / "summary.json", results, args, run_name)
    manifest = {
        "run_name": run_name,
        "args": {k: v for k, v in vars(args).items() if k != "api_key"},
        "git_commit": _git_commit(),
        "records": len(results),
        "databases": sorted({r["db"] for r in results}),
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info("Wrote %s", output_dir)
    return summary
