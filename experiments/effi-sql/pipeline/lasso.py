from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from .config import CACHE_DIR, LASSO_SEED, MAX_FEEDBACK_FAILURES, ROW_PREVIEW_LIMIT
from lasso_api import (
    Dataset,
    dequote_sql,
    execution_test,
    generate_datasets,
    has_schema_tables,
    merge_datasets,
)


def lasso_sql(sql: str) -> str:
    """Normalize SQL identifiers to match Lasso's unquoted schema convention."""
    return dequote_sql(sql or "", dialect="postgres")


def _cache_path(db: str, ddl: str, sql: str, seed: int) -> str:
    key = hashlib.sha256(f"{db}\n{seed}\n{ddl}\n{sql}".encode("utf-8")).hexdigest()[:32]
    path = CACHE_DIR / "lasso" / db / f"{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def _write_atomic(path: str, payload: Dict[str, Any]) -> None:
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, default=str)
    os.replace(tmp, path)


def generate_suite(
    db: str,
    ddl_lasso: str,
    sql_lasso: str,
    seed: int = LASSO_SEED,
    refresh: bool = False,
) -> Tuple[List[Dataset], Optional[str]]:
    """Generate and cache a Lasso test-data suite for one query."""
    path = _cache_path(db, ddl_lasso, sql_lasso, seed)
    if not refresh and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        datasets = [Dataset.from_dict(item) for item in payload.get("datasets", [])]
        return datasets, payload.get("error")

    try:
        datasets = generate_datasets(ddl_lasso, sql_lasso, seed=seed)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        _write_atomic(path, {"datasets": [], "error": error, "sql": sql_lasso})
        return [], error

    serialized = [ds.to_dict() for ds in datasets]
    _write_atomic(path, {"datasets": serialized, "error": None, "sql": sql_lasso})
    return datasets, None


def _cap_rows(rows: Any, limit: int = ROW_PREVIEW_LIMIT) -> tuple[Any, int]:
    if rows is None:
        return None, 0
    rows_list = list(rows)
    return rows_list[:limit], len(rows_list)


def verify_with_lasso(
    db: str,
    ddl_lasso: str,
    base_lasso: str,
    prediction_lasso: str,
    base_suite: Optional[List[Dataset]] = None,
    seed: int = LASSO_SEED,
    refresh: bool = False,
    max_distinct_failures: int = MAX_FEEDBACK_FAILURES,
) -> Tuple[Dict[str, Any], List[Dataset], Optional[str]]:
    """
    Verify ``prediction_lasso`` against ``base_lasso`` on in-memory PGlite using
    lazy two-way dataset generation:
      1. Fast-path table-less queries (e.g. ``VALUES`` / ``generate_series``).
      2. Execute ``base_suite`` first; stop early once ``max_distinct_failures``
         distinct failure reasons/strategies are collected.
      3. Only if ``base_suite`` passes with 0 failures, generate and execute
         ``prediction_suite`` on any newly discovered datasets.
    """
    result: Dict[str, Any] = {
        "datasets": 0,
        "eq": 0,
        "failures": [],
        "infra_errors": [],
        "status": "INFRA_ERROR",
        "base_gen_error": None,
        "pred_gen_error": None,
        "tableless": False,
    }

    if not has_schema_tables(base_lasso, ddl_lasso, dialect="postgres") and not has_schema_tables(
        prediction_lasso, ddl_lasso, dialect="postgres"
    ):
        result["tableless"] = True
        result["datasets"] = 1
        res = execution_test(
            schema="",
            dataset="",
            gold_sql=base_lasso,
            prediction_sql=prediction_lasso,
            dialect="postgres",
            allow_extra_columns_in_q2=False,
            strict_column_ordering=True,
            include_cex=False,
        )
        if res.get("status") == "EQ_EXEC":
            result["eq"] = 1
            result["status"] = "VERIFIED"
        else:
            base_rows, base_total = _cap_rows(res.get("gold_sql_result"))
            pred_rows, pred_total = _cap_rows(res.get("prediction_sql_result"))
            result["failures"].append(
                {
                    "strategy_name": "TablelessExecution",
                    "tags": ["tableless"],
                    "description": "Direct PostgreSQL evaluation for query without base-table references.",
                    "insert_statements": [],
                    "status": res.get("status"),
                    "reason": res.get("reason"),
                    "error_message": res.get("error_message"),
                    "base_sql_result": base_rows,
                    "base_total_rows": base_total,
                    "prediction_sql_result": pred_rows,
                    "prediction_total_rows": pred_total,
                }
            )
            result["status"] = "REFUTED"
        return result, base_suite or [], None

    base_gen_error: Optional[str] = None
    if base_suite is None:
        base_suite, base_gen_error = generate_suite(
            db, ddl_lasso, base_lasso, seed=seed, refresh=refresh
        )
    result["base_gen_error"] = base_gen_error

    seen_signatures: set[tuple[str, ...]] = set()
    distinct_failure_groups: set[tuple[str, str]] = set()

    def _run_datasets(suite: List[Dataset]) -> None:
        for ds in merge_datasets(suite, drop_empty=True):
            sig = tuple(sorted(ds.insert_statements))
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)
            result["datasets"] += 1

            dataset_sql = "\n".join(ds.insert_statements)
            try:
                res = execution_test(
                    schema=ddl_lasso,
                    dataset=dataset_sql,
                    gold_sql=base_lasso,
                    prediction_sql=prediction_lasso,
                    dialect="postgres",
                    allow_extra_columns_in_q2=False,
                    strict_column_ordering=True,
                    include_cex=False,
                )
            except Exception as exc:
                result["infra_errors"].append(
                    {
                        "strategy_name": ds.strategy_name,
                        "tags": ds.tags,
                        "error_message": f"{type(exc).__name__}: {exc}",
                    }
                )
                continue

            status = res.get("status", "")
            if status == "EQ_EXEC":
                result["eq"] += 1
                continue

            if status in ("ERROR_SCHEMA_LOADING", "ERROR_DATASET_LOADING"):
                result["infra_errors"].append(
                    {
                        "strategy_name": ds.strategy_name,
                        "tags": ds.tags,
                        "error_message": res.get("error_message"),
                    }
                )
                continue

            base_rows, base_total = _cap_rows(res.get("gold_sql_result"))
            pred_rows, pred_total = _cap_rows(res.get("prediction_sql_result"))
            result["failures"].append(
                {
                    "strategy_name": ds.strategy_name,
                    "tags": ds.tags,
                    "description": ds.description,
                    "insert_statements": ds.insert_statements,
                    "status": status,
                    "reason": res.get("reason"),
                    "error_message": res.get("error_message"),
                    "base_sql_result": base_rows,
                    "base_total_rows": base_total,
                    "prediction_sql_result": pred_rows,
                    "prediction_total_rows": pred_total,
                }
            )
            distinct_failure_groups.add((res.get("reason") or status, ds.strategy_name))
            if max_distinct_failures > 0 and len(distinct_failure_groups) >= max_distinct_failures:
                return

    _run_datasets(base_suite or [])

    # Lazy two-way data generation: only synthesize datasets from prediction_lasso
    # if base_suite did not already refute it.
    if not result["failures"]:
        pred_suite, pred_gen_error = generate_suite(
            db, ddl_lasso, prediction_lasso, seed=seed, refresh=refresh
        )
        result["pred_gen_error"] = pred_gen_error
        _run_datasets(pred_suite)

    if result["failures"]:
        result["status"] = "REFUTED"
    elif result["eq"] > 0:
        result["status"] = "VERIFIED"
    else:
        result["status"] = "INFRA_ERROR"

    return result, base_suite or [], base_gen_error
