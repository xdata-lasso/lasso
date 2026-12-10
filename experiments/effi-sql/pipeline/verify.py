from __future__ import annotations

import json
import statistics
from typing import Any, Dict, List, Optional, Tuple

import psycopg2

from .config import ROW_PREVIEW_LIMIT, pg_config_for_db
from lasso_api import compare_query_results


def _is_syntax_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "syntax error" in msg or exc.__class__.__name__ == "SyntaxError"


def fetch_real_db_rows(
    db: str, sql: str, timeout_ms: int = 120000
) -> Tuple[Optional[List[tuple]], Optional[str], Optional[str]]:
    """
    Execute a read-only query on the real PostgreSQL benchmark database.
    Returns ``(rows, error_status, error_message)``.
    """
    try:
        conn = psycopg2.connect(connect_timeout=10, **pg_config_for_db(db))
        conn.set_session(readonly=True, autocommit=True)
    except Exception as exc:
        return None, "ERROR_CONNECTION", f"{type(exc).__name__}: {exc}"

    try:
        with conn.cursor() as cur:
            cur.execute(f"SET statement_timeout = {int(timeout_ms)}")
            cur.execute(sql)
            rows = list(cur.fetchall()) if cur.description is not None else []
        return rows, None, None
    except Exception as exc:
        status = "ERROR_SYNTAX" if _is_syntax_error(exc) else "ERROR_QUERY_EXECUTION"
        return None, status, f"{type(exc).__name__}: {exc}"
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _cap_rows(rows: Optional[List[tuple]], limit: int = ROW_PREVIEW_LIMIT) -> Tuple[Optional[List[tuple]], int]:
    if rows is None:
        return None, 0
    return rows[:limit], len(rows)


def real_db_check(
    db: str,
    base_sql: str,
    prediction_sql: str,
    base_rows_cache: Optional[Dict[str, Any]] = None,
    timeout_ms: int = 120000,
) -> Dict[str, Any]:
    """
    Compare ``prediction_sql`` against ``base_sql`` on the real benchmark database.
    Caches ``base_sql``'s result rows in ``base_rows_cache`` so ``base_sql`` runs
    only once per benchmark query across repair rounds.
    """
    if base_rows_cache is not None and "loaded" in base_rows_cache:
        base_rows = base_rows_cache["rows"]
        base_err_status = base_rows_cache["err_status"]
        base_err_msg = base_rows_cache["err_msg"]
    else:
        base_rows, base_err_status, base_err_msg = fetch_real_db_rows(
            db, base_sql, timeout_ms=timeout_ms
        )
        if base_rows_cache is not None:
            base_rows_cache["loaded"] = True
            base_rows_cache["rows"] = base_rows
            base_rows_cache["err_status"] = base_err_status
            base_rows_cache["err_msg"] = base_err_msg

    if base_err_status:
        return {
            "status": base_err_status,
            "reason": None,
            "error_message": f"Original query failed on real DB: {base_err_msg}",
            "base_sql_result": None,
            "base_total_rows": 0,
            "prediction_sql_result": None,
            "prediction_total_rows": 0,
        }

    pred_rows, pred_err_status, pred_err_msg = fetch_real_db_rows(
        db, prediction_sql, timeout_ms=timeout_ms
    )
    base_preview, base_total = _cap_rows(base_rows)
    if pred_err_status:
        return {
            "status": pred_err_status,
            "reason": None,
            "error_message": pred_err_msg,
            "base_sql_result": base_preview,
            "base_total_rows": base_total,
            "prediction_sql_result": None,
            "prediction_total_rows": 0,
        }

    cmp_res = compare_query_results(
        gold_res=base_rows or [],
        pred_res=pred_rows or [],
        gold_sql=base_sql,
        allow_extra_columns_in_q2=False,
        strict_column_ordering=True,
    )
    pred_preview, pred_total = _cap_rows(pred_rows)
    return {
        "status": cmp_res.get("status"),
        "reason": cmp_res.get("reason"),
        "error_message": cmp_res.get("error_message"),
        "base_sql_result": base_preview,
        "base_total_rows": base_total,
        "prediction_sql_result": pred_preview,
        "prediction_total_rows": pred_total,
    }


def _explain_execution_time(cur: Any, sql: str) -> tuple[float, Any]:
    statement = sql.strip().rstrip(";")
    cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + statement)
    row = cur.fetchone()
    data = row[0]
    if isinstance(data, str):
        data = json.loads(data)
    if isinstance(data, list):
        data = data[0]
    return float(data["Execution Time"]), data.get("Plan")


def time_queries(
    db: str,
    queries: Dict[str, str],
    n_runs: int = 3,
    timeout_ms: int = 300000,
) -> Dict[str, Dict[str, Any]]:
    """Warm up once, then time all queries in interleaved rounds; return medians."""
    out: Dict[str, Dict[str, Any]] = {
        label: {"times_ms": [], "median_ms": None, "error": None, "plan": None}
        for label in queries
    }
    try:
        conn = psycopg2.connect(connect_timeout=10, **pg_config_for_db(db))
        conn.set_session(readonly=True, autocommit=True)
    except Exception as exc:
        for value in out.values():
            value["error"] = f"{type(exc).__name__}: {exc}"
        return out

    cur = conn.cursor()
    try:
        cur.execute(f"SET statement_timeout = {int(timeout_ms)}")
        for label, sql in queries.items():
            if not sql or not sql.strip():
                out[label]["error"] = "empty SQL"
                continue
            try:
                _explain_execution_time(cur, sql)
            except Exception as exc:
                out[label]["error"] = f"{type(exc).__name__}: {exc}"

        labels = list(queries)
        for run_idx in range(max(1, int(n_runs))):
            # Rotate the start position so each query is not systematically
            # measured first or last in every round.
            offset = run_idx % len(labels) if labels else 0
            run_labels = labels[offset:] + labels[:offset]
            for label in run_labels:
                sql = queries[label]
                if out[label]["error"]:
                    continue
                try:
                    elapsed, plan = _explain_execution_time(cur, sql)
                    out[label]["times_ms"].append(elapsed)
                    out[label]["plan"] = plan
                except Exception as exc:
                    out[label]["error"] = f"{type(exc).__name__}: {exc}"

        for value in out.values():
            if value["times_ms"]:
                value["median_ms"] = float(statistics.median(value["times_ms"]))
    finally:
        try:
            cur.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
    return out
