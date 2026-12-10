from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import sqlglot
from sqlglot import exp

from .config import MAX_FEEDBACK_FAILURES, ROW_PREVIEW_LIMIT

_FENCE_RE = re.compile(r"```(?:sql)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_SQL_START_RE = re.compile(r"^\s*(?:select|with)\b", re.IGNORECASE)


def format_plan(plan: Any, max_lines: int = 100) -> str:
    """Compact, readable rendering of a PostgreSQL EXPLAIN (FORMAT JSON) plan."""
    if isinstance(plan, list):
        if not plan:
            return "(plan unavailable)"
        first = plan[0]
        plan = first.get("Plan", first) if isinstance(first, dict) else first
    if not isinstance(plan, dict):
        return str(plan)[:4000]

    lines: List[str] = []
    keys = [
        "Node Type",
        "Relation Name",
        "Alias",
        "Join Type",
        "Strategy",
        "Parent Relationship",
        "Startup Cost",
        "Total Cost",
        "Plan Rows",
        "Plan Width",
        "Actual Startup Time",
        "Actual Total Time",
        "Actual Rows",
        "Actual Loops",
        "Filter",
        "Index Cond",
        "Hash Cond",
        "Merge Cond",
        "Join Filter",
        "Recheck Cond",
        "Sort Key",
        "Group Key",
        "Sort Method",
        "Parallel Aware",
    ]

    def walk(node: Dict[str, Any], depth: int) -> None:
        if len(lines) >= max_lines or not isinstance(node, dict):
            return
        parts = []
        for key in keys:
            if key not in node:
                continue
            value = node[key]
            if value in (None, "", []):
                continue
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(v) for v in value)
            parts.append(f"{key}={value}")
        lines.append("  " * depth + "; ".join(parts))
        for child in node.get("Plans", []) or []:
            walk(child, depth + 1)

    walk(plan, 0)
    if len(lines) >= max_lines:
        lines.append("... (plan truncated)")
    return "\n".join(lines) if lines else "(plan unavailable)"


def build_initial_prompt(real_ddl: str, base_sql: str, plan_text: str) -> str:
    return f"""You are an expert PostgreSQL query optimizer.

Rewrite the slow query below so that it executes faster on PostgreSQL while preserving
the query's semantics.

### Schema
```sql
{real_ddl.strip()}
```

### Original slow query
```sql
{base_sql.strip()}
```

### PostgreSQL EXPLAIN plan
```
{plan_text.strip()}
```

Return exactly one complete PostgreSQL SELECT statement inside a single ```sql fenced block.
Do not include explanations outside the block."""


def build_repair_prompt(
    real_ddl: str,
    base_sql: str,
    previous_sql: Optional[str],
    feedback: str,
    attempt_no: int,
) -> str:
    prev = previous_sql.strip() if previous_sql else "(not valid SQL)"
    return f"""You are repairing a PostgreSQL query that failed semantic-equivalence checks.

The original slow query is the query we wanted to optimize and serves as the semantic
specification. Your previous attempt was executed and failed the checks listed below.
Fix **all** failures and return one complete rewrite that is semantically equivalent
to the original slow query. Do not return the original slow query unchanged: optimize it
so it runs faster while preserving its semantics.

Do not special-case an individual test database. Fix the underlying logic while keeping
the query fast.

### Schema
```sql
{real_ddl.strip()}
```

### Original slow query (the query to optimize / semantic specification)
```sql
{base_sql.strip()}
```

### Your previous attempt (attempt {attempt_no - 1})
```sql
{prev}
```

### Failures of the previous attempt
{feedback.strip()}

Return exactly one complete PostgreSQL SELECT statement inside a single ```sql fenced block.
Do not include explanations outside the block."""


def extract_sql(text: str) -> tuple[Optional[str], Optional[str]]:
    """Return ``(sql, error)``. ``error`` is set if the response is not one SELECT."""
    blocks = _FENCE_RE.findall(text or "")
    sql: Optional[str] = None
    for block in blocks:
        candidate = block.strip()
        if _SQL_START_RE.match(candidate):
            sql = candidate
            break
    if sql is None:
        stripped = (text or "").strip()
        if _SQL_START_RE.match(stripped):
            sql = stripped

    if not sql:
        return None, "no SQL statement found in the model response"

    try:
        parsed = [node for node in sqlglot.parse(sql, read="postgres") if node is not None]
    except Exception as exc:
        return sql, f"SQL parse error: {exc}"

    if len(parsed) != 1:
        return sql, f"expected exactly one SQL statement, got {len(parsed)}"

    allowed = (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)
    if not isinstance(parsed[0], allowed):
        return sql, f"response is not a read-only SELECT query (parsed as {type(parsed[0]).__name__})"
    return sql, None


def _fmt_rows(rows: Any, total_count: Optional[int] = None, limit: int = ROW_PREVIEW_LIMIT) -> str:
    if rows is None:
        return "(query did not return rows)"
    rows_list = list(rows)
    actual_total = total_count if total_count is not None else len(rows_list)
    shown = rows_list[:limit]
    body = "\n".join(repr(tuple(row)) for row in shown) if shown else "(empty result)"
    if actual_total > limit:
        body += (
            f"\n... (Note: output was trimmed to the first {limit} of {actual_total} total rows; "
            f"{actual_total - limit} rows omitted)"
        )
    return body


def _fmt_dataset(insert_statements: List[str], limit: int = 80) -> str:
    statements = [s for s in insert_statements if s and s.strip()]
    shown = statements[:limit]
    body = "\n".join(shown)
    if len(statements) > limit:
        body += f"\n-- ... ({len(statements) - limit} more INSERT statements omitted)"
    return body


def _select_minimal_failures(
    failures: List[Dict[str, Any]], max_examples: int = MAX_FEEDBACK_FAILURES
) -> List[Dict[str, Any]]:
    """Select concise, non-redundant counterexamples across distinct failure reasons/strategies."""
    if len(failures) <= max_examples:
        return failures
    ranked = sorted(
        failures,
        key=lambda f: (
            0 if (f.get("base_sql_result") or f.get("prediction_sql_result")) else 1,
            len(f.get("insert_statements") or []),
        ),
    )
    selected: List[Dict[str, Any]] = []
    seen_groups: set[tuple[str, str]] = set()
    for failure in ranked:
        group = (
            failure.get("reason") or failure.get("status") or "",
            failure.get("strategy_name") or "",
        )
        if group in seen_groups:
            continue
        seen_groups.add(group)
        selected.append(failure)
        if len(selected) >= max_examples:
            return selected

    for failure in ranked:
        if failure not in selected:
            selected.append(failure)
            if len(selected) >= max_examples:
                break
    return selected


def format_static_feedback(raw_response: str, error: str) -> str:
    preview = (raw_response or "").strip()
    if len(preview) > 800:
        preview = preview[:800] + "\n... (response preview trimmed)"
    return f"""### Static validation failed
Your response could not be accepted as a single read-only PostgreSQL SELECT statement.
Error: {error}

Response preview:
```
{preview}
```
"""


def format_real_db_feedback(real_db: Dict[str, Any]) -> str:
    status = real_db.get("status")
    reason = real_db.get("reason")
    error = real_db.get("error_message")
    lines = [
        "### Real-database check failed",
        "The original slow query and your query were executed on the real benchmark database and produced different results.",
        f"Status: {status}",
    ]
    if reason:
        lines.append(f"Reason: {reason}")
    if error:
        lines.append(f"Error: {error}")
    lines.append("")
    lines.append("Original query result (expected):")
    lines.append(
        _fmt_rows(
            real_db.get("base_sql_result"),
            total_count=real_db.get("base_total_rows"),
        )
    )
    lines.append("")
    lines.append("Your query result (actual):")
    lines.append(
        _fmt_rows(
            real_db.get("prediction_sql_result"),
            total_count=real_db.get("prediction_total_rows"),
        )
    )
    return "\n".join(lines)


def format_lasso_feedback(lasso: Dict[str, Any], max_examples: int = MAX_FEEDBACK_FAILURES) -> str:
    failures = lasso.get("failures", []) or []
    shown_failures = _select_minimal_failures(failures, max_examples=max_examples)
    lines = [
        "### Lasso-generated test databases that failed",
        (
            f"The original query and your query were executed on {lasso.get('datasets', 0)} generated test "
            f"databases ({lasso.get('eq', 0)} matched, {len(failures)} failed)."
        ),
    ]
    if len(failures) > len(shown_failures):
        lines.append(
            f"Showing {len(shown_failures)} representative minimal counterexamples below "
            f"({len(failures) - len(shown_failures)} additional failing databases omitted)."
        )
    lines.append("")

    for idx, failure in enumerate(shown_failures, start=1):
        lines.append(f"#### Failing test database {idx}")
        lines.append(f"Strategy: {failure.get('strategy_name', '')}")
        tags = failure.get("tags") or []
        if tags:
            lines.append(f"Tags: {', '.join(tags)}")
        desc = failure.get("description")
        if desc:
            lines.append(f"Description: {desc}")
        lines.append(f"Failure status: {failure.get('status')}")
        if failure.get("reason"):
            lines.append(f"Reason: {failure.get('reason')}")
        if failure.get("error_message"):
            lines.append(f"Error: {failure.get('error_message')}")
        inserts = failure.get("insert_statements") or []
        if inserts:
            lines.append("Test database:")
            lines.append("```sql")
            lines.append(_fmt_dataset(inserts))
            lines.append("```")
        lines.append("Original query result (expected):")
        lines.append(
            _fmt_rows(
                failure.get("base_sql_result"),
                total_count=failure.get("base_total_rows"),
            )
        )
        lines.append("Your query result (actual):")
        lines.append(
            _fmt_rows(
                failure.get("prediction_sql_result"),
                total_count=failure.get("prediction_total_rows"),
            )
        )
        lines.append("")

    return "\n".join(lines)
