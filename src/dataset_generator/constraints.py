"""
Phase 1: Constraint Collection
================================

Walks the parsed query AST and schema DDL to populate ColumnSpec objects
— one per equivalence class — with all relevant constraints.

This module is responsible ONLY for gathering constraints. It does not
produce concrete values (Phase 2) or build rows (Phase 3).

Sub-steps:
  1. Schema constraints — PK, UNIQUE, CHECK, VARCHAR limits, data types
  2. Query predicates   — WHERE/HAVING literals (EQ, IN, range, LIKE, NEQ)
  2b. Complex predicates — Arithmetic expressions solved via Z3
  3. Query structure     — GROUP BY marking, COUNT(DISTINCT) marking
  4. Row count           — HAVING COUNT, subquery inequalities, LIMIT/OFFSET
  5. Parameter overrides — Externally injected values (from attack strategies)
"""

import logging
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

import sqlglot
import sqlglot.expressions as exp

from dataset_generator.constraint_solver import (
    get_check_constraints_for_column,
)
from dataset_generator.equivalence import find_unfiltered_fk_antijoin_null_cols
from dataset_generator.value_generator import (
    coerce_literal_for_column,
    synthesize_string_of_length,
    value_matching_like_pattern,
)
from dataset_generator.utils import safe_max, safe_min

from dataset_generator.types import ColumnSpec, UnionFind, col_key
from dataset_generator.utils import (
    compute_additive_sum_values,
    compute_ratio_comparison_values,
    compute_self_offset_values,
    compute_temporal_diff_values,
    extract_additive_sum_patterns,
    extract_ratio_comparison_patterns,
    extract_self_offset_patterns,
    extract_temporal_diff_patterns,
    find_column_equivalence_roots,
    next_distinct_value,
)
from models import Schema
from parser import _extract_length_meta, _extract_substring_meta, _extract_temporal_meta
from z3_solver import solve_query_constraints

logger = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════════
# Helpers: Literal parsing and coercion
# ════════════════════════════════════════════════════════════════

def _parse_char_limit(data_type: str) -> Optional[int]:
    """Extract VARCHAR(N) / CHAR(N) limit from a data type string."""
    match = re.search(r'(?:(?:var)?char|character\s+varying)\s*\((\d+)\)', data_type.lower())
    return int(match.group(1)) if match else None


def _resolve_target_lengths(
    length_lits: List[dict],
) -> Tuple[List[int], Optional[int], Optional[int], Set[int]]:
    """
    Resolve effective character-length bounds `(target_lengths, min_len, max_len, disallowed_lens)`
    for a column from predicates over `LENGTH(col)` / `CHAR_LENGTH(col)` / `LENGTH(SUBSTRING(col, start))`.
    """
    req_lens: List[int] = []
    min_len: Optional[int] = None
    max_len: Optional[int] = None
    disallowed_lens: Set[int] = set()

    for lit in length_lits:
        raw_val = lit.get("value")
        if raw_val in (None, "NULL"):
            continue
        try:
            raw_n = int(float(raw_val))
        except (ValueError, TypeError):
            continue
        offset = int(lit.get("length_offset") or 0)
        op = (lit.get("operator") or "EQ").upper()

        if op in ("EQ", "IN"):
            if raw_n <= 0 and offset > 0:
                max_len = min(max_len, offset) if max_len is not None else offset
            else:
                eff = max(0, raw_n + offset)
                if eff not in req_lens:
                    req_lens.append(eff)
        elif op == "GT":
            expr_min = max(0, raw_n + 1)
            eff = 0 if expr_min == 0 else (expr_min + offset)
            min_len = max(min_len, eff) if min_len is not None else eff
        elif op in ("GTE", "BETWEENLOWER"):
            expr_min = max(0, raw_n)
            eff = 0 if expr_min == 0 else (expr_min + offset)
            min_len = max(min_len, eff) if min_len is not None else eff
        elif op == "LT":
            expr_max = max(0, raw_n - 1)
            eff = 0 if (raw_n - 1 <= 0 and offset == 0) else max(0, expr_max + offset)
            max_len = min(max_len, eff) if max_len is not None else eff
        elif op in ("LTE", "BETWEENUPPER"):
            expr_max = max(0, raw_n)
            eff = 0 if (raw_n <= 0 and offset == 0) else max(0, expr_max + offset)
            max_len = min(max_len, eff) if max_len is not None else eff
        elif op in ("NEQ", "NOT IN"):
            if raw_n <= 0 and offset > 0:
                eff_min = 1 + offset
                min_len = max(min_len, eff_min) if min_len is not None else eff_min
            else:
                disallowed_lens.add(max(0, raw_n + offset))

    if req_lens:
        targets = list(req_lens)
    elif min_len is not None and max_len is not None:
        cand = max(1, min_len) if (max_len >= 1 and min_len == 0) else min_len
        if cand in disallowed_lens:
            for t in range(min_len, max_len + 1):
                if t not in disallowed_lens:
                    cand = t
                    break
        targets = [cand]
    elif min_len is not None:
        cand = max(1, min_len)
        while cand in disallowed_lens:
            cand += 1
        targets = [cand]
    elif max_len is not None:
        cand = min(max_len, 5) if max_len >= 1 else 0
        while cand in disallowed_lens and cand > 0:
            cand -= 1
        targets = [cand]
    else:
        cand = 5
        while cand in disallowed_lens:
            cand += 1
        targets = [cand]

    return targets, min_len, max_len, disallowed_lens


def _matches_sql_like(val: Any, pattern: str) -> bool:
    """Check if `val` matches a SQL LIKE / ILIKE pattern."""
    if val is None:
        return False
    regex_parts = ["^"]
    for ch in str(pattern):
        if ch == "%":
            regex_parts.append(".*")
        elif ch == "_":
            regex_parts.append(".")
        else:
            regex_parts.append(re.escape(ch))
    regex_parts.append("$")
    return bool(re.match("".join(regex_parts), str(val), flags=re.IGNORECASE | re.DOTALL))


def _apply_single_column_numeric_check_bounds(spec: ColumnSpec) -> None:
    """
    Propagate single-column numeric CHECK bounds (e.g. CHECK (col >= 0),
    CHECK (col > 0), CHECK (col <= 100), CHECK (col BETWEEN a AND b)) into
    ``spec.lower`` / ``spec.upper`` when the column has a query range bound
    or a single-column DDL CHECK upper bound, ensuring range stepping and
    aggregate upper-bound analysis stay within both query and DDL CHECK bounds.
    """
    if (
        not spec.check_exprs
        or not spec.column
        or spec.is_temporal
        or spec.column.is_temporal
    ):
        return
    dt_lower = (spec.data_type or spec.column.data_type or "").lower()
    if not (spec.column.is_numeric or any(k in dt_lower for k in ("int", "real", "floa", "doub", "num", "dec"))):
        return

    is_int_col = "int" in dt_lower
    col_up = spec.column.name.upper()
    check_lower: Optional[Any] = None
    check_upper: Optional[Any] = None

    def _extract_check_num(node: Optional[exp.Expression]) -> Optional[Any]:
        curr = node
        while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
            curr = curr.this
        raw_s: Optional[str] = None
        if isinstance(curr, exp.Literal) and not curr.is_string:
            raw_s = str(curr.this)
        elif isinstance(curr, exp.Neg) and isinstance(curr.this, exp.Literal) and not curr.this.is_string:
            raw_s = "-" + str(curr.this.this)
        if raw_s is None:
            return None
        val = coerce_literal_for_column(spec.column, raw_s)
        return val if isinstance(val, (int, float)) and not isinstance(val, bool) else None

    for cc in spec.check_exprs:
        expr = cc.get("expression")
        if expr is None:
            continue
        ref_cols = {c.name.upper() for c in expr.find_all(exp.Column) if c.name}
        if len(ref_cols) != 1 or col_up not in ref_cols:
            continue

        comp_types = (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between)
        comp_nodes = ([expr] if isinstance(expr, comp_types) else []) + [
            n for n in expr.find_all(comp_types) if n is not expr
        ]
        for comp in comp_nodes:
            if comp.args.get("negate"):
                continue
            has_or_not_arith = False
            curr_p = comp.parent
            while curr_p and curr_p is not expr.parent:
                if isinstance(curr_p, (exp.Or, exp.Not, exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod)):
                    has_or_not_arith = True
                    break
                curr_p = curr_p.parent
            if has_or_not_arith:
                continue

            if isinstance(comp, exp.Between):
                b_this = comp.this
                while isinstance(b_this, (exp.Paren, exp.Cast, exp.TryCast)):
                    b_this = b_this.this
                if isinstance(b_this, exp.Column) and (b_this.name or "").upper() == col_up:
                    low_v = _extract_check_num(comp.args.get("low"))
                    high_v = _extract_check_num(comp.args.get("high"))
                    if low_v is not None:
                        check_lower = safe_max(check_lower, low_v) if check_lower is not None else low_v
                    if high_v is not None:
                        check_upper = safe_min(check_upper, high_v) if check_upper is not None else high_v
                continue

            l_node = comp.left
            while isinstance(l_node, (exp.Paren, exp.Cast, exp.TryCast)):
                l_node = l_node.this
            r_node = comp.right
            while isinstance(r_node, (exp.Paren, exp.Cast, exp.TryCast)):
                r_node = r_node.this

            col_on_left = True
            c_val = None
            if isinstance(l_node, exp.Column) and (l_node.name or "").upper() == col_up:
                c_val = _extract_check_num(r_node)
                col_on_left = True
            elif isinstance(r_node, exp.Column) and (r_node.name or "").upper() == col_up:
                c_val = _extract_check_num(l_node)
                col_on_left = False
            if c_val is None:
                continue

            op_cls = type(comp)
            if not col_on_left:
                flip_map = {exp.GT: exp.LT, exp.GTE: exp.LTE, exp.LT: exp.GT, exp.LTE: exp.GTE}
                op_cls = flip_map.get(op_cls, op_cls)

            if op_cls is exp.GTE:
                check_lower = safe_max(check_lower, c_val) if check_lower is not None else c_val
            elif op_cls is exp.GT:
                step_v: Any = int(c_val) + 1 if is_int_col else (c_val + 1.0 if isinstance(c_val, float) else c_val + 1)
                eff_up = spec.upper if spec.upper is not None else check_upper
                if eff_up is not None:
                    try:
                        if float(step_v) > float(eff_up):
                            step_v = (float(c_val) + float(eff_up)) / 2.0 if float(c_val) < float(eff_up) else c_val
                    except (ValueError, TypeError):
                        pass
                check_lower = safe_max(check_lower, step_v) if check_lower is not None else step_v
            elif op_cls is exp.LTE:
                check_upper = safe_min(check_upper, c_val) if check_upper is not None else c_val
            elif op_cls is exp.LT:
                step_v = int(c_val) - 1 if is_int_col else (c_val - 1.0 if isinstance(c_val, float) else c_val - 1)
                eff_low = spec.lower if spec.lower is not None else check_lower
                if eff_low is not None:
                    try:
                        if float(step_v) < float(eff_low):
                            step_v = (float(eff_low) + float(c_val)) / 2.0 if float(eff_low) < float(c_val) else c_val
                    except (ValueError, TypeError):
                        pass
                check_upper = safe_min(check_upper, step_v) if check_upper is not None else step_v

    if spec.lower is None and spec.upper is None and check_upper is None:
        return

    cand_low = (
        safe_max(spec.lower, check_lower)
        if (spec.lower is not None and check_lower is not None)
        else (spec.lower if spec.lower is not None else check_lower)
    )
    cand_up = (
        safe_min(spec.upper, check_upper)
        if (spec.upper is not None and check_upper is not None)
        else (spec.upper if spec.upper is not None else check_upper)
    )
    if cand_low is not None and cand_up is not None:
        try:
            if float(cand_low) <= float(cand_up):
                spec.lower = cand_low
                spec.upper = cand_up
            elif check_upper is not None:
                spec.upper = cand_up
                if check_lower is not None and float(check_lower) <= float(cand_up):
                    spec.lower = check_lower
                else:
                    spec.lower = None
        except (ValueError, TypeError):
            pass
    else:
        if cand_low is not None:
            spec.lower = cand_low
        if cand_up is not None:
            spec.upper = cand_up


def _apply_literal_to_spec(spec: ColumnSpec, literal: dict) -> None:
    """
    Apply a single WHERE/HAVING predicate literal to a ColumnSpec.

    Dispatches on the operator type to update the appropriate ColumnSpec field:
      EQ / IN       → spec.required   (values that must appear)
      GT / GTE      → spec.lower      (lower bound)
      LT / LTE      → spec.upper      (upper bound)
      NEQ / NOT IN  → spec.disallowed  (values to avoid)
      LIKE / ILIKE  → spec.required    (a value matching the pattern)
      IS NULL       → spec.required    (None)
      IS NOT NULL   → spec.disallowed  (None)

    Args:
        spec:    The ColumnSpec to update.
        literal: A dict with keys 'value', 'operator', and optionally 'table'/'column'.
    """
    val = literal["value"]
    op = literal.get("operator", "EQ").upper()

    # NULL handling
    if val == "NULL":
        if op in ("IS", "EQ", "IS NULL"):
            spec.required.append(None)
        elif op in ("IS NOT", "NEQ", "NOT EQ", "IS NOT NULL"):
            spec.disallowed.add(None)
        return

    if literal.get("is_length_expr"):
        targets, _, _, _ = _resolve_target_lengths([literal])
        for t_len in targets:
            syn_val = synthesize_string_of_length(spec.column, t_len, override_limit=spec.char_limit)
            if syn_val not in spec.required:
                spec.required.append(syn_val)
        return

    # Type coercion
    column = spec.column
    fmt = literal.get("strftime_format")
    is_temporal = bool(
        spec.is_temporal
        or (column and column.is_temporal)
        or literal.get("is_temporal_expr")
        or fmt
    )
    if is_temporal:
        spec.is_temporal = True
    if column:
        val = coerce_literal_for_column(column, val)
        if is_temporal:
            val = _coerce_temporal(val, op, fmt)
    else:
        if is_temporal:
            val = _coerce_temporal(val, op, fmt)
        elif isinstance(val, str) and val.lstrip('-').replace('.', '', 1).isdigit():
            val = float(val) if '.' in val else int(val)

    # Operator dispatch
    if op in ("LIKE", "ILIKE"):
        if any(_matches_sql_like(rv, str(val)) for rv in spec.required if rv is not None):
            return
        matched_val = (
            value_matching_like_pattern(column, str(val))
            if column
            else str(val).replace('%', '').replace('_', '')
        )
        if matched_val not in spec.required:
            spec.required.append(matched_val)
    elif op in ("EQ", "IN"):
        if val not in spec.required:
            spec.required.append(val)
    elif op in ("GT", "GTE", "BETWEENLOWER"):
        spec.lower = safe_max(spec.lower, val) if spec.lower is not None else val
    elif op in ("LT", "LTE", "BETWEENUPPER"):
        spec.upper = safe_min(spec.upper, val) if spec.upper is not None else val
    elif op in ("NEQ", "NOT IN"):
        spec.disallowed.add(val)
    elif op in ("NOT LIKE", "NOT ILIKE"):
        if column:
            spec.disallowed.add(value_matching_like_pattern(column, str(val)))
        spec.disallowed.add(str(val))


def _coerce_temporal(val: Any, op: str, fmt: Optional[str] = None) -> Any:
    """
    Coerce temporal literal values to valid date strings.

    Handles edge cases where the literal is a bare time ("12:30"), a year
    integer (2020), a month integer (1–12), a STRFTIME format extraction,
    or the keyword "NOW". For inequality operators (GT/LT), the value is
    shifted to ensure strict satisfaction of the bound.
    """
    if fmt == "%Y":
        s_val = str(val).strip()
        if s_val.lstrip("-").isdigit():
            y = int(s_val)
            if op == "GT":
                y += 1
            elif op == "LT":
                y -= 1
            if op in ("LTE", "BETWEENUPPER"):
                return f"{y:04d}-12-31"
            return f"{y:04d}-01-01"
    elif fmt == "%m":
        s_val = str(val).strip()
        if s_val.isdigit() and 1 <= int(s_val) <= 12:
            m = int(s_val)
            if op == "GT" and m < 12:
                m += 1
            elif op == "LT" and m > 1:
                m -= 1
            if op in ("LTE", "BETWEENUPPER"):
                return f"2023-{m:02d}-28"
            return f"2023-{m:02d}-01"
    elif fmt == "%d":
        s_val = str(val).strip()
        if s_val.isdigit() and 1 <= int(s_val) <= 31:
            d = int(s_val)
            if op == "GT" and d < 28:
                d += 1
            elif op == "LT" and d > 1:
                d -= 1
            return f"2023-01-{min(d, 28):02d}"
    elif fmt == "%Y-%m" and isinstance(val, str) and re.match(r"^\d{4}-\d{2}$", val.strip()):
        parts = val.strip().split("-")
        y, m = int(parts[0]), int(parts[1])
        if 1 <= m <= 12:
            if op == "GT":
                m += 1
                if m > 12:
                    y += 1
                    m = 1
            elif op == "LT":
                m -= 1
                if m < 1:
                    y -= 1
                    m = 12
            if op in ("LTE", "BETWEENUPPER"):
                return f"{y:04d}-{m:02d}-28"
            return f"{y:04d}-{m:02d}-01"

    if isinstance(val, str) and ":" in val and "-" not in val:
        if op in ("LT", "LTE"):
            return "0000-01-01"
        elif op in ("GT", "GTE"):
            return "9999-12-31"
    elif isinstance(val, str) and val.lower() == "now":
        if op in ("LT", "LTE"):
            return "0999-01-01"
        elif op in ("GT", "GTE"):
            return "2030-01-01"
        else:
            return "2020-01-01"
    elif (
        op not in ("EQ", "IN", "NEQ", "NOT IN")
        and isinstance(val, (int, float))
        and float(val).is_integer()
        and len(str(abs(int(val)))) == 4
    ):
        y = int(val)
        if op == "GT": y += 1
        elif op == "LT": y -= 1
        return f"{y:04d}-01-01"
    elif (
        op not in ("EQ", "IN", "NEQ", "NOT IN")
        and isinstance(val, str)
        and len(val) == 4
        and val.isdigit()
    ):
        y = int(val)
        if op == "GT": y += 1
        elif op == "LT": y -= 1
        return f"{y:04d}-01-01"
    return val


def _resolve_literal_root(
    literal: dict, equiv: UnionFind, alias_to_table: Dict[str, str], schema: Schema
) -> Tuple[str, str]:
    """
    Map a WHERE/HAVING literal to its equivalence class root.

    If the literal has no explicit table qualifier, searches the enclosing
    SELECT's immediate table sources first (lexical scope), then falls back
    to all known aliases/tables in the schema to find which table owns the column.
    Returns the union-find root for the resolved (alias, column) pair.
    """
    alias = literal["table"]
    col = literal["column"]
    if alias and alias.upper() not in alias_to_table and not schema.find_table(alias):
        alias = ""
    if not alias:
        for scope_alias in literal.get("scope_tables") or []:
            t_name = alias_to_table.get(scope_alias.upper(), scope_alias)
            st = schema.find_table(t_name)
            if st and schema.find_column(st, col):
                alias = scope_alias
                break
    if not alias:
        for a, t_name in alias_to_table.items():
            st = schema.find_table(t_name)
            if st and schema.find_column(st, col):
                alias = a
                break
        if not alias:
            for t_name in schema.tables:
                if schema.find_column(t_name, col):
                    alias = t_name
                    break
    return equiv.find(col_key(alias, col))


# ════════════════════════════════════════════════════════════════
# Helpers: Metadata filling and subquery marking
# ════════════════════════════════════════════════════════════════

def _fill_column_metadata(
    spec: ColumnSpec, root: Tuple[str, str],
    equiv: UnionFind, alias_to_table: Dict[str, str], schema: Schema
) -> None:
    """
    Fill column/type metadata for a ColumnSpec that was created from a query
    predicate (which provides a value but not necessarily the Column object).

    Searches alias_to_table entries whose alias or table name matches the
    root's table component, then looks up the column in the schema.
    """
    _, col_upper = root
    for a, t_name in alias_to_table.items():
        if a.upper() == root[0] or t_name.upper() == root[0]:
            st = schema.find_table(t_name)
            if st:
                col = schema.find_column(st, col_upper)
                if col:
                    spec.column = col
                    spec.data_type = col.data_type
                    spec.is_temporal = spec.is_temporal or col.is_temporal
                    spec.table_name = st
                    return


def _mark_subquery_specs(
    specs: Dict[Tuple[str, str], ColumnSpec], parsed_query: Dict[str, Any],
    equiv: UnionFind, alias_to_table: Dict[str, str], schema: Schema
) -> None:
    """
    Mark specs whose constraints originate from subquery predicates.

    Two cases:
      1. WHERE literals flagged with ``is_subquery=True`` by the parser.
      2. Comparison operators (>, <, >=, <=, !=) where one operand is a
         subquery containing AVG — marks the outer column as is_avg_subquery_col
         so that value resolution can produce spread-out values.
    """
    root_literals: Dict[Tuple[str, str], List[dict]] = {}
    for literal in parsed_query.get("where_literals", []):
        root = _resolve_literal_root(literal, equiv, alias_to_table, schema)
        root_literals.setdefault(root, []).append(literal)

    for root, lits in root_literals.items():
        if any(lit.get("is_subquery") for lit in lits):
            if root in specs:
                specs[root].is_subquery = True

    ast = parsed_query.get("ast")
    if ast:
        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NEQ)):
            left = comp.left
            right = comp.right
            subq_in_right = right if isinstance(right, exp.Subquery) else (right.find(exp.Subquery) if right else None)
            subq_in_left = left if isinstance(left, exp.Subquery) else (left.find(exp.Subquery) if left else None)
            subq = subq_in_right or subq_in_left
            other = left if subq_in_right else right
            if subq and subq.find(exp.Avg):
                cols = list(other.find_all(exp.Column))
                if cols:
                    first_col = cols[0]
                    t_alias = first_col.table
                    c_name = first_col.name
                    tables_to_check = [t_alias] if t_alias else list(alias_to_table.keys())
                    for t in tables_to_check:
                        root = equiv.find(col_key(t, c_name))
                        spec = specs.setdefault(root, ColumnSpec())
                        if spec.column is None:
                            _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                        spec.is_avg_subquery_col = True

            # If outer comparison involves a subquery aggregate (MAX, MIN, AVG, etc.)
            # on the same table, ensure filtered columns in subquery have an alternative
            # value so outer rows are not all forced into the subquery's partition
            if subq and subq.find((exp.Max, exp.Min, exp.Avg, exp.Sum, exp.Count)):
                subq_tables = {t.name.upper() for t in subq.find_all(exp.Table)}
                outer_tables = {t.name.upper() for t in ast.find_all(exp.Table) if t.find_ancestor(exp.Subquery) is None}
                common_tables = subq_tables.intersection(outer_tables)
                if common_tables:
                    for w in subq.find_all(exp.Where):
                        for eq in w.find_all(exp.EQ):
                            c_node = eq.left if isinstance(eq.left, exp.Column) else (eq.right if isinstance(eq.right, exp.Column) else None)
                            lit_node = eq.right if c_node is eq.left else eq.left
                            if c_node and isinstance(lit_node, exp.Literal):
                                c_t = (c_node.table or "").upper()
                                tables_to_check = [c_t] if c_t in alias_to_table else list(alias_to_table.keys())
                                for t in tables_to_check:
                                    t_name = alias_to_table.get(t, t).upper()
                                    if t_name in common_tables:
                                        root = equiv.find(col_key(t, c_node.name))
                                        spec = specs.setdefault(root, ColumnSpec())
                                        if spec.column is None:
                                            _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                                        if spec.column and len(spec.required) <= 1:
                                            curr_req = spec.required[0] if spec.required else lit_node.name
                                            alt_val = next_distinct_value(spec.column, curr_req, schema=schema, table_name=t_name)
                                            if alt_val not in spec.required:
                                                spec.required.append(alt_val)

                    # Also mark the compared column so value resolution spreads its values
                    outer_cols = list(other.find_all(exp.Column))
                    if outer_cols:
                        first_col = outer_cols[0]
                        c_t = (first_col.table or "").upper()
                        tables_to_check = [c_t] if c_t in alias_to_table else list(alias_to_table.keys())
                        for t in tables_to_check:
                            root = equiv.find(col_key(t, first_col.name))
                            outer_spec = specs.setdefault(root, ColumnSpec())
                            if outer_spec.column is None:
                                _fill_column_metadata(outer_spec, root, equiv, alias_to_table, schema)
                            outer_spec.is_avg_subquery_col = True


# ════════════════════════════════════════════════════════════════
# Helpers: Query structure analysis
# ════════════════════════════════════════════════════════════════

def _get_reaggregated_inner_group_cols(ast: Optional[exp.Expression]) -> Set[str]:
    """
    Identify inner GROUP BY column names (G_inner \\ G_outer) that are grouped in a
    CTE or derived-table subquery `sel_inner` (without a HAVING clause or filtered
    aggregate alias) and then re-aggregated by an outer SELECT `sel_outer` over a
    strict subset of grouping keys G_outer.

    To allow `sel_inner` to emit multiple distinct groups per outer group G_outer,
    columns in G_inner \\ G_outer must vary across rows rather than repeating a
    single constant group value.
    """
    if not ast:
        return set()

    named_selects: Dict[str, List[exp.Select]] = {}
    for sq in ast.find_all((exp.CTE, exp.Subquery)):
        if sq.alias:
            sub_sel = sq.this if isinstance(sq.this, exp.Select) else sq.find(exp.Select)
            if sub_sel:
                named_selects.setdefault(sq.alias.upper(), []).append(sub_sel)
    if not named_selects:
        return set()

    alias_to_base_col: Dict[str, str] = {}
    all_agg_aliases: Set[str] = set()
    count_agg_aliases: Set[str] = set()
    min_max_agg_aliases: Set[str] = set()
    scalar_agg_aliases: Set[str] = set()
    scalar_agg_source_counts: Dict[str, Set[str]] = {}
    for sub_sels in named_selects.values():
        for sub_sel in sub_sels:
            for expr in sub_sel.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias and expr.find(exp.AggFunc):
                    all_agg_aliases.add(expr.alias.upper())
                    if isinstance(expr.this, (exp.Min, exp.Max)):
                        min_max_agg_aliases.add(expr.alias.upper())
    for sub_sels in named_selects.values():
        for sub_sel in sub_sels:
            is_ungrouped = not bool(sub_sel.args.get("group"))
            for expr in sub_sel.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias:
                    if isinstance(expr.this, exp.Column) and expr.this.name:
                        alias_to_base_col[expr.alias.upper()] = expr.this.name.upper()
                    if expr.find(exp.Count) or any(
                        not s.find(exp.Column) for s in expr.find_all(exp.Sum)
                    ):
                        count_agg_aliases.add(expr.alias.upper())
                    if is_ungrouped and expr.find(exp.AggFunc):
                        scalar_agg_aliases.add(expr.alias.upper())
                    elif expr.find(exp.Avg) and any(
                        c.name and c.name.upper() in all_agg_aliases
                        for c in expr.this.find_all(exp.Column)
                    ):
                        scalar_agg_aliases.add(expr.alias.upper())

    changed_cnt = True
    while changed_cnt:
        changed_cnt = False
        for sub_sels in named_selects.values():
            for sub_sel in sub_sels:
                for expr in sub_sel.expressions or []:
                    if (
                        isinstance(expr, exp.Alias)
                        and expr.alias
                        and expr.alias.upper() not in count_agg_aliases
                    ):
                        if (
                            isinstance(expr.this, exp.Column)
                            and expr.this.name
                            and expr.this.name.upper() in count_agg_aliases
                        ) or (
                            expr.find(exp.Sum)
                            and any(
                                c.name and c.name.upper() in count_agg_aliases
                                for s in expr.find_all(exp.Sum)
                                for c in s.find_all(exp.Column)
                            )
                        ):
                            count_agg_aliases.add(expr.alias.upper())
                            changed_cnt = True

    for sub_sels in named_selects.values():
        for sub_sel in sub_sels:
            for expr in sub_sel.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias and expr.alias.upper() in scalar_agg_aliases:
                    for c in expr.this.find_all(exp.Column):
                        if c.name and c.name.upper() in count_agg_aliases:
                            scalar_agg_source_counts.setdefault(expr.alias.upper(), set()).add(c.name.upper())

    def _collect_gb_names(group_node: Optional[exp.Group]) -> Set[str]:
        names: Set[str] = set()
        if not group_node:
            return names
        for c in group_node.find_all(exp.Column):
            if c.name:
                cu = c.name.upper()
                names.add(cu)
                while cu in alias_to_base_col and alias_to_base_col[cu] not in names:
                    cu = alias_to_base_col[cu]
                    names.add(cu)
        return names

    def _expand_gb_names_in_select(names: Set[str], scope_sel: exp.Select, excluded: Set[str]) -> Set[str]:
        out = set(names)
        eq_changed = True
        while eq_changed:
            eq_changed = False
            for eq_node in scope_sel.find_all(exp.EQ):
                if eq_node.find_ancestor(exp.Select) is not scope_sel:
                    continue
                if isinstance(eq_node.left, exp.Column) and isinstance(eq_node.right, exp.Column):
                    ln = (eq_node.left.name or "").upper()
                    rn = (eq_node.right.name or "").upper()
                    if ln and rn:
                        if ln in out and rn not in out and rn not in excluded:
                            out.add(rn)
                            eq_changed = True
                        elif rn in out and ln not in out and ln not in excluded:
                            out.add(ln)
                            eq_changed = True
        return out

    named_aliases_in_query: Set[str] = set(named_selects.keys())
    for t_node in ast.find_all(exp.Table):
        if t_node.name and t_node.name.upper() in named_selects and t_node.alias:
            named_aliases_in_query.add(t_node.alias.upper())

    compared_cols: Set[str] = set()
    for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)):
        l_subq = comp.left if isinstance(comp.left, exp.Subquery) else (comp.left.find(exp.Subquery) if comp.left else None)
        r_subq = comp.right if isinstance(comp.right, exp.Subquery) else (comp.right.find(exp.Subquery) if comp.right else None)
        has_scalar_agg_col = bool(
            scalar_agg_aliases
            and any(c.name and c.name.upper() in scalar_agg_aliases for c in comp.find_all(exp.Column))
        )
        is_agg_subq_comp = bool(
            (l_subq and l_subq.find(exp.AggFunc))
            or (r_subq and r_subq.find(exp.AggFunc))
            or has_scalar_agg_col
        )
        comp_aggs = list(comp.find_all(exp.AggFunc))
        comp_cols = [c for c in comp.find_all(exp.Column) if c.name]
        is_single_col_lit_comp = len(comp_cols) == 1 and (
            isinstance(comp.left, exp.Literal) or isinstance(comp.right, exp.Literal)
        )
        for c in comp_cols:
            cu = c.name.upper()
            if comp_aggs and c.find_ancestor(exp.AggFunc) in comp_aggs:
                if is_agg_subq_comp and cu in count_agg_aliases:
                    compared_cols.add(cu)
                continue
            if cu in scalar_agg_aliases:
                if cu in scalar_agg_source_counts:
                    compared_cols.update(scalar_agg_source_counts[cu])
                continue
            if cu in min_max_agg_aliases and is_single_col_lit_comp:
                continue
            if not is_agg_subq_comp:
                if c.table and c.table.upper() not in named_aliases_in_query:
                    continue
                compared_cols.add(cu)
            elif cu in count_agg_aliases:
                compared_cols.add(cu)

    reaggregated: Set[str] = set()
    for sel_outer in ast.find_all(exp.Select):
        outer_group = sel_outer.args.get("group")
        direct_outer_agg = bool(outer_group) or any(
            ag.find_ancestor(exp.Select) is sel_outer
            and ag.find_ancestor(exp.Window) is None
            for ag in sel_outer.find_all(exp.AggFunc)
        )
        has_where_agg_subq = any(
            not isinstance(sq.parent, (exp.From, exp.Join))
            and sq.find_ancestor(exp.Select) is sel_outer
            and sq.find(exp.AggFunc) is not None
            for sq in sel_outer.find_all(exp.Subquery)
        )
        if not direct_outer_agg and not has_where_agg_subq:
            continue

        outer_gb_cols = _collect_gb_names(outer_group)
        outer_comp_cols: Set[str] = set()
        if not direct_outer_agg:
            for comp in sel_outer.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)):
                if comp.find_ancestor(exp.Select) is sel_outer:
                    for c in comp.find_all(exp.Column):
                        if c.name:
                            cu = c.name.upper()
                            outer_comp_cols.add(cu)
                            while cu in alias_to_base_col and alias_to_base_col[cu] not in outer_comp_cols:
                                cu = alias_to_base_col[cu]
                                outer_comp_cols.add(cu)

        def _immediate_inner_selects(scope_sel: exp.Select) -> List[exp.Select]:
            out_sels: List[exp.Select] = []
            with_node = scope_sel.args.get("with_")
            local_ctes: Dict[str, List[exp.Select]] = {}
            if with_node:
                for cte in with_node.expressions or []:
                    if cte.alias:
                        c_sel = cte.this if isinstance(cte.this, exp.Select) else cte.find(exp.Select)
                        if c_sel:
                            local_ctes.setdefault(cte.alias.upper(), []).append(c_sel)
            for t_node in scope_sel.find_all(exp.Table):
                if t_node.find_ancestor(exp.Select) is scope_sel and t_node.name:
                    t_up = t_node.name.upper()
                    if t_up in local_ctes:
                        out_sels.extend(local_ctes[t_up])
                    elif t_up in named_selects:
                        out_sels.extend(named_selects[t_up])
            for sq_node in scope_sel.find_all(exp.Subquery):
                if isinstance(sq_node.parent, (exp.From, exp.Join)) and sq_node.find_ancestor(exp.Select) is scope_sel:
                    if isinstance(sq_node.this, exp.Select):
                        out_sels.append(sq_node.this)
            return out_sels

        inner_selects: List[exp.Select] = []
        queue_inner = _immediate_inner_selects(sel_outer)
        visited_inner: Set[int] = set()
        while queue_inner:
            cur_inner = queue_inner.pop(0)
            if id(cur_inner) in visited_inner:
                continue
            visited_inner.add(id(cur_inner))
            if cur_inner.args.get("group"):
                inner_selects.append(cur_inner)
            else:
                has_cur_direct_agg = any(
                    ag.find_ancestor(exp.Select) is cur_inner
                    and ag.find_ancestor(exp.Window) is None
                    for ag in cur_inner.find_all(exp.AggFunc)
                )
                if not has_cur_direct_agg:
                    queue_inner.extend(_immediate_inner_selects(cur_inner))

        for sel_inner in inner_selects:
            inner_group = sel_inner.args.get("group")
            if not inner_group:
                continue
            inner_having = sel_inner.args.get("having")
            if inner_having and (
                inner_having.find((exp.Count, exp.Case, exp.If))
                or any(not s.find(exp.Column) for s in inner_having.find_all(exp.Sum))
                or any(
                    c.name and c.name.upper() in count_agg_aliases
                    for c in inner_having.find_all(exp.Column)
                )
            ):
                continue
            inner_where = sel_inner.args.get("where")
            if inner_where and any(
                sq.find(exp.Group) and sq.find(exp.AggFunc)
                for sq in inner_where.find_all(exp.Subquery)
            ):
                continue
            inner_agg_aliases = {
                e.alias.upper()
                for e in sel_inner.expressions
                if isinstance(e, exp.Alias) and e.alias and e.find(exp.AggFunc)
            } | {
                c.name.upper()
                for e in sel_inner.expressions
                for c in (
                    [e]
                    if isinstance(e, exp.Column)
                    else ([e.this] if isinstance(e, exp.Alias) and isinstance(e.this, exp.Column) else [])
                )
                if c.name and c.name.upper() in all_agg_aliases
            }
            if not direct_outer_agg and not (inner_agg_aliases & outer_comp_cols):
                continue
            if direct_outer_agg:
                outer_aggs = [
                    ag for ag in sel_outer.find_all(exp.AggFunc)
                    if ag.find_ancestor(exp.Select) is sel_outer
                    and ag.find_ancestor(exp.Window) is None
                ]
                if outer_aggs and all(bool(list(ag.find_all(exp.Column))) for ag in outer_aggs):
                    outer_agg_cols: Set[str] = set()
                    for ag in outer_aggs:
                        for c in ag.find_all(exp.Column):
                            if c.name:
                                cu = c.name.upper()
                                outer_agg_cols.add(cu)
                                while cu in alias_to_base_col and alias_to_base_col[cu] not in outer_agg_cols:
                                    cu = alias_to_base_col[cu]
                                    outer_agg_cols.add(cu)
                    inner_proj_cols: Set[str] = set(inner_agg_aliases)
                    for e in sel_inner.expressions or []:
                        if isinstance(e, exp.Alias) and e.alias:
                            cu = e.alias.upper()
                            inner_proj_cols.add(cu)
                            while cu in alias_to_base_col and alias_to_base_col[cu] not in inner_proj_cols:
                                cu = alias_to_base_col[cu]
                                inner_proj_cols.add(cu)
                        elif isinstance(e, exp.Column) and e.name:
                            cu = e.name.upper()
                            inner_proj_cols.add(cu)
                            while cu in alias_to_base_col and alias_to_base_col[cu] not in inner_proj_cols:
                                cu = alias_to_base_col[cu]
                                inner_proj_cols.add(cu)
                    if outer_agg_cols and inner_proj_cols and not (inner_proj_cols & outer_agg_cols):
                        continue
            if inner_agg_aliases & compared_cols:
                continue
            inner_gb_cols = _collect_gb_names(inner_group)
            diff_gb = inner_gb_cols - outer_gb_cols
            if diff_gb:
                reaggregated.update(_expand_gb_names_in_select(diff_gb, sel_inner, outer_gb_cols))

    return reaggregated


def _is_singleton_having_group(
    group_node: exp.Group, ast: Optional[exp.Expression] = None
) -> bool:
    """
    Check if `group_node` belongs to a SELECT scope whose HAVING clause (or outer
    predicate on a projected COUNT alias) constrains the group cardinality to at
    most 1 (e.g. `HAVING COUNT(*) = 1`, `COUNT(*) <= 1`, `COUNT(*) < 2`), without
    any co-occurring multi-row lower bound (`COUNT(*) > 1`, `>= 2`).
    """
    sel = group_node.find_ancestor(exp.Select)
    if not sel:
        return False

    has_singleton_bound = False
    has_multi_bound = False

    def _eval_count_comp(
        comp: exp.Expression,
        count_on_left: bool,
        lit_node: exp.Literal,
        boundary_root: exp.Expression,
    ) -> None:
        nonlocal has_singleton_bound, has_multi_bound
        if lit_node.is_string:
            return
        try:
            val = float(lit_node.this)
        except (ValueError, TypeError):
            return

        op_cls = type(comp)
        if not count_on_left:
            flip_map = {
                exp.GT: exp.LT,
                exp.GTE: exp.LTE,
                exp.LT: exp.GT,
                exp.LTE: exp.GTE,
                exp.EQ: exp.EQ,
                exp.NEQ: exp.NEQ,
            }
            op_cls = flip_map.get(op_cls, op_cls)

        not_cnt = 0
        curr = comp.parent
        while curr and curr is not boundary_root:
            if isinstance(curr, exp.Not):
                not_cnt += 1
            curr = curr.parent
        is_neg = (not_cnt % 2 == 1) ^ bool(comp.args.get("negate"))
        if is_neg:
            neg_map = {
                exp.GT: exp.LTE,
                exp.GTE: exp.LT,
                exp.LT: exp.GTE,
                exp.LTE: exp.GT,
                exp.EQ: exp.NEQ,
                exp.NEQ: exp.EQ,
            }
            op_cls = neg_map.get(op_cls, op_cls)

        if (
            (op_cls is exp.EQ and val == 1)
            or (op_cls is exp.LTE and val == 1)
            or (op_cls is exp.LT and 1 < val <= 2)
        ):
            has_singleton_bound = True
        elif (
            (op_cls is exp.GT and val >= 1)
            or (op_cls is exp.GTE and val > 1)
            or (op_cls is exp.EQ and val > 1)
            or (op_cls is exp.NEQ and val == 1)
        ):
            has_multi_bound = True

    count_aliases = {
        expr.alias.upper()
        for expr in (sel.expressions or [])
        if isinstance(expr, exp.Alias) and expr.alias and isinstance(expr.this, exp.Count)
    }

    having = sel.args.get("having")
    if having:
        for comp in having.find_all((exp.EQ, exp.LTE, exp.LT, exp.GT, exp.GTE, exp.NEQ)):
            if comp.find_ancestor(exp.Select) is not sel:
                continue
            l, r = comp.left, comp.right
            l_is_cnt = isinstance(l, exp.Count) or (
                isinstance(l, exp.Column) and (l.name or "").upper() in count_aliases
            )
            r_is_cnt = isinstance(r, exp.Count) or (
                isinstance(r, exp.Column) and (r.name or "").upper() in count_aliases
            )
            if l_is_cnt and isinstance(r, exp.Literal):
                _eval_count_comp(comp, True, r, having)
            elif r_is_cnt and isinstance(l, exp.Literal):
                _eval_count_comp(comp, False, l, having)

    if ast and count_aliases:
        valid_parent_aliases: Set[str] = set()
        if isinstance(sel.parent, (exp.Subquery, exp.CTE)) and sel.parent.alias:
            p_alias = sel.parent.alias.upper()
            valid_parent_aliases.add(p_alias)
            if isinstance(sel.parent, exp.CTE):
                for t_ref in ast.find_all(exp.Table):
                    if (t_ref.name or "").upper() == p_alias and t_ref.alias:
                        valid_parent_aliases.add(t_ref.alias.upper())
        for comp in ast.find_all((exp.EQ, exp.LTE, exp.LT, exp.GT, exp.GTE, exp.NEQ)):
            if comp.find_ancestor(exp.Select) is sel:
                continue
            l, r = comp.left, comp.right
            if isinstance(l, exp.Column) and (l.name or "").upper() in count_aliases and isinstance(r, exp.Literal):
                if not l.table or not valid_parent_aliases or l.table.upper() in valid_parent_aliases:
                    _eval_count_comp(comp, True, r, ast)
            elif isinstance(r, exp.Column) and (r.name or "").upper() in count_aliases and isinstance(l, exp.Literal):
                if not r.table or not valid_parent_aliases or r.table.upper() in valid_parent_aliases:
                    _eval_count_comp(comp, False, l, ast)

    return bool(has_singleton_bound and not has_multi_bound)


def get_singleton_having_group_cols(ast: Optional[exp.Expression]) -> Set[str]:
    """
    Identify GROUP BY column names (uppercase) that appear in singleton-constrained
    GROUP BY clauses (e.g. `HAVING COUNT(*) = 1`) and do not appear in any
    non-singleton GROUP BY clause in the query.
    """
    if not ast:
        return set()

    singleton_cols: Set[str] = set()
    multi_cols: Set[str] = set()

    for sub_group in ast.find_all(exp.Group):
        sel = sub_group.find_ancestor(exp.Select)
        col_names: Set[str] = set()
        for c in sub_group.find_all(exp.Column):
            if not c.name:
                continue
            col_names.add(c.name.upper())
            if not c.table and sel:
                for sel_expr in sel.expressions or []:
                    if isinstance(sel_expr, exp.Alias) and (sel_expr.alias or "").upper() == c.name.upper():
                        for inner_c in sel_expr.this.find_all(exp.Column):
                            if inner_c.name:
                                col_names.add(inner_c.name.upper())
        if _is_singleton_having_group(sub_group, ast):
            singleton_cols.update(col_names)
        else:
            multi_cols.update(col_names)

    return singleton_cols - multi_cols


def _collect_group_by_roots(
    specs: Dict[Tuple[str, str], ColumnSpec], parsed_query: Dict[str, Any],
    equiv: UnionFind, alias_to_table: Dict[str, str]
) -> None:
    """
    Mark ``is_group_key=True`` on ColumnSpecs for columns in GROUP BY.

    Group-key columns will have their values *repeated* during padding
    (Phase 2) so that multiple rows share the same group-key value,
    producing meaningful groups for aggregate functions.
    """
    ast = parsed_query.get("ast")
    if not ast and parsed_query.get("raw_query"):
        try:
            ast = sqlglot.parse_one(parsed_query.get("raw_query"))
        except Exception:
            ast = None

    if not ast:
        return

    reaggregated_inner_cols = _get_reaggregated_inner_group_cols(ast)
    singleton_only_cols = get_singleton_having_group_cols(ast)
    excluded_group_cols = reaggregated_inner_cols | singleton_only_cols

    all_agg_aliases: Set[str] = set()
    scalar_agg_aliases: Set[str] = set()
    count_agg_aliases: Set[str] = set()
    scalar_agg_source_counts: Dict[str, Set[str]] = {}
    outer_avg_group_roots: Set[Tuple[str, str]] = set()
    for sq in ast.find_all((exp.CTE, exp.Subquery)):
        sub_sel = sq.this if isinstance(sq.this, exp.Select) else sq.find(exp.Select)
        if not sub_sel:
            continue
        for expr in sub_sel.expressions or []:
            if isinstance(expr, exp.Alias) and expr.alias and expr.find(exp.AggFunc):
                all_agg_aliases.add(expr.alias.upper())
                if expr.find(exp.Count) or any(
                    not s.find(exp.Column) for s in expr.find_all(exp.Sum)
                ):
                    count_agg_aliases.add(expr.alias.upper())

    changed_cnt = True
    while changed_cnt:
        changed_cnt = False
        for sq in ast.find_all((exp.CTE, exp.Subquery)):
            sub_sel = sq.this if isinstance(sq.this, exp.Select) else sq.find(exp.Select)
            if not sub_sel:
                continue
            for expr in sub_sel.expressions or []:
                if (
                    isinstance(expr, exp.Alias)
                    and expr.alias
                    and expr.alias.upper() not in count_agg_aliases
                ):
                    if (
                        isinstance(expr.this, exp.Column)
                        and expr.this.name
                        and expr.this.name.upper() in count_agg_aliases
                    ) or (
                        expr.find(exp.Sum)
                        and any(
                            c.name and c.name.upper() in count_agg_aliases
                            for s in expr.find_all(exp.Sum)
                            for c in s.find_all(exp.Column)
                        )
                    ):
                        count_agg_aliases.add(expr.alias.upper())
                        all_agg_aliases.add(expr.alias.upper())
                        changed_cnt = True

    for sq in ast.find_all((exp.CTE, exp.Subquery)):
        sub_sel = sq.this if isinstance(sq.this, exp.Select) else sq.find(exp.Select)
        if not sub_sel:
            continue
        is_ungrouped = not bool(sub_sel.args.get("group"))
        for expr in sub_sel.expressions or []:
            if isinstance(expr, exp.Alias) and expr.alias:
                is_grouped_avg_over_agg = bool(
                    not is_ungrouped
                    and expr.find(exp.Avg)
                    and any(
                        c.name and c.name.upper() in all_agg_aliases
                        for c in expr.this.find_all(exp.Column)
                    )
                )
                if (is_ungrouped and expr.find(exp.AggFunc)) or is_grouped_avg_over_agg:
                    scalar_agg_aliases.add(expr.alias.upper())
                    for c in expr.this.find_all(exp.Column):
                        if c.name and c.name.upper() in count_agg_aliases:
                            scalar_agg_source_counts.setdefault(expr.alias.upper(), set()).add(c.name.upper())
                    if is_grouped_avg_over_agg and any(
                        c.name and c.name.upper() in count_agg_aliases
                        for c in expr.this.find_all(exp.Column)
                    ):
                        for r in find_column_equivalence_roots(sub_sel.args.get("group"), equiv, alias_to_table):
                            outer_avg_group_roots.add(r)

    strict_subq_count_aliases: Set[str] = set()
    for comp in ast.find_all((exp.GT, exp.LT, exp.NEQ)):
        l_subq = comp.left if isinstance(comp.left, exp.Subquery) else (comp.left.find(exp.Subquery) if comp.left else None)
        r_subq = comp.right if isinstance(comp.right, exp.Subquery) else (comp.right.find(exp.Subquery) if comp.right else None)
        has_scalar_agg = bool(
            scalar_agg_aliases
            and any(c.name and c.name.upper() in scalar_agg_aliases for c in comp.find_all(exp.Column))
        )
        if (l_subq and l_subq.find(exp.AggFunc)) or (r_subq and r_subq.find(exp.AggFunc)) or has_scalar_agg:
            comp_aggs = list(comp.find_all(exp.AggFunc))
            for c in comp.find_all(exp.Column):
                if not c.name:
                    continue
                cu = c.name.upper()
                if cu in scalar_agg_aliases:
                    if cu in scalar_agg_source_counts:
                        strict_subq_count_aliases.update(scalar_agg_source_counts[cu])
                    continue
                if not (comp_aggs and c.find_ancestor(exp.AggFunc) in comp_aggs) or cu in count_agg_aliases:
                    strict_subq_count_aliases.add(cu)
            where_anc = comp.find_ancestor(exp.Where)
            if where_anc:
                sel_where_anc = where_anc.find_ancestor(exp.Select)
                if sel_where_anc and sel_where_anc.args.get("group"):
                    for r in find_column_equivalence_roots(sel_where_anc.args.get("group"), equiv, alias_to_table):
                        outer_avg_group_roots.add(r)

    count_avg_group_roots: Set[Tuple[str, str]] = set()
    if strict_subq_count_aliases:
        for sq in ast.find_all((exp.CTE, exp.Subquery)):
            sub_sel = sq.this if isinstance(sq.this, exp.Select) else sq.find(exp.Select)
            if not sub_sel or not sub_sel.args.get("group"):
                continue
            has_compared_count_alias = any(
                isinstance(e, exp.Alias)
                and e.alias
                and e.alias.upper() in strict_subq_count_aliases
                and (e.find(exp.Count) or e.alias.upper() in count_agg_aliases)
                for e in (sub_sel.expressions or [])
            )
            if has_compared_count_alias:
                for r in find_column_equivalence_roots(sub_sel.args.get("group"), equiv, alias_to_table):
                    count_avg_group_roots.add(r)

    grouped_where_eq_roots: Set[Tuple[str, str]] = set()
    for sel_node in ast.find_all(exp.Select):
        if not sel_node.args.get("group"):
            continue
        sel_where = sel_node.args.get("where")
        if not sel_where:
            continue
        for eq_node in sel_where.find_all((exp.EQ, exp.In)):
            if eq_node.find_ancestor(exp.Select) is not sel_node:
                continue
            not_cnt = 0
            curr_p = eq_node.parent
            while curr_p and curr_p is not sel_where:
                if isinstance(curr_p, exp.Not):
                    not_cnt += 1
                curr_p = curr_p.parent
            if (not_cnt % 2 == 1) ^ bool(eq_node.args.get("negate")):
                continue
            if any(isinstance(lit, exp.Literal) for lit in eq_node.find_all(exp.Literal)):
                for r in find_column_equivalence_roots(eq_node, equiv, alias_to_table):
                    grouped_where_eq_roots.add(r)

    def _mark_reagg_group_roots(group_node: exp.Group) -> None:
        gb_roots = find_column_equivalence_roots(group_node, equiv, alias_to_table)
        reagg_roots = [r for r in gb_roots if r[1].upper() in reaggregated_inner_cols and r not in count_avg_group_roots]
        has_varying_reagg_root = any(
            r not in specs or specs[r].must_be_unique or len(specs[r].required) != 1
            for r in reagg_roots
        )
        for root in gb_roots:
            if root[1].upper() in excluded_group_cols and root not in count_avg_group_roots:
                if (
                    not has_varying_reagg_root
                    and root[1].upper() in reaggregated_inner_cols
                    and root not in grouped_where_eq_roots
                    and root in specs
                    and len(specs[root].required) == 1
                ):
                    specs[root].is_asymmetric_group_key = True
                continue
            spec = specs.setdefault(root, ColumnSpec())
            spec.is_group_key = True

    group_ast = ast.args.get("group")
    if group_ast and not _is_singleton_having_group(group_ast, ast):
        _mark_reagg_group_roots(group_ast)

    for sub_group in ast.find_all(exp.Group):
        if _is_singleton_having_group(sub_group, ast):
            continue
        _mark_reagg_group_roots(sub_group)

    for gb in parsed_query.get("group_by", []):
        t_alias = gb.get("table", "")
        c_name = gb.get("column", "")
        if c_name.upper() in excluded_group_cols:
            continue
        tables_to_check = (
            [t_alias]
            if (t_alias and t_alias.upper() in alias_to_table)
            else list(alias_to_table.keys())
        )
        for t in tables_to_check:
            root = equiv.find(col_key(t, c_name))
            if root[1].upper() in excluded_group_cols and root not in count_avg_group_roots:
                continue
            if root in specs:
                specs[root].is_group_key = True

    compared_col_names: Set[str] = {
        c.name.upper()
        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NEQ, exp.EQ, exp.Between))
        for c in comp.find_all(exp.Column)
        if c.name
    }
    changed_comp = True
    while changed_comp:
        changed_comp = False
        for sel_node in ast.find_all(exp.Select):
            for expr in sel_node.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias and expr.alias.upper() in compared_col_names:
                    for inner_c in expr.this.find_all(exp.Column):
                        if inner_c.name and inner_c.name.upper() not in compared_col_names:
                            compared_col_names.add(inner_c.name.upper())
                            changed_comp = True

    for win_node in ast.find_all(exp.Window):
        fn = win_node.this
        fn_name = (fn.name if isinstance(fn, exp.Anonymous) else (fn.key if fn else "")).upper()
        is_lead_lag = isinstance(fn, (exp.Lead, exp.Lag))
        is_rank_win = isinstance(fn, (exp.RowNumber, exp.Rank, exp.DenseRank)) or fn_name in (
            "RANK", "DENSE_RANK", "ROW_NUMBER"
        )
        is_compared_agg_win = (
            (isinstance(fn, (exp.Avg, exp.Sum, exp.Min, exp.Max, exp.Count)) or is_rank_win)
            and (
                win_node.find_ancestor((exp.Where, exp.Having, exp.Join)) is not None
                or (
                    isinstance(win_node.parent, exp.Alias)
                    and win_node.parent.alias
                    and win_node.parent.alias.upper() in compared_col_names
                )
            )
        )
        if is_lead_lag or is_compared_agg_win:
            arg_roots = (
                set(find_column_equivalence_roots(win_node.this, equiv, alias_to_table))
                if is_compared_agg_win and not is_rank_win
                else set()
            )
            cross_table_join_roots: Set[Tuple[str, str]] = set()
            if isinstance(fn, (exp.Avg, exp.Sum, exp.Min, exp.Max)) and win_node.args.get("order"):
                arg_aliases = {
                    (c.table or "").upper()
                    for c in fn.find_all(exp.Column)
                    if c.name and (c.table or "").upper() in alias_to_table
                }
                ord_aliases = {
                    (c.table or "").upper()
                    for c in win_node.args["order"].find_all(exp.Column)
                    if c.name and (c.table or "").upper() in alias_to_table
                }
                other_ord_aliases = ord_aliases - arg_aliases
                enc_sel = win_node.find_ancestor(exp.Select)
                if arg_aliases and other_ord_aliases and enc_sel:
                    arg_sel_roots = {
                        equiv.find(col_key(a, c.name))
                        for c in enc_sel.find_all(exp.Column)
                        if c.name
                        for a in [(c.table or "").upper()]
                        if a in arg_aliases
                    }
                    ord_sel_roots = {
                        equiv.find(col_key(a, c.name))
                        for c in enc_sel.find_all(exp.Column)
                        if c.name
                        for a in [(c.table or "").upper()]
                        if a in other_ord_aliases
                    }
                    cross_table_join_roots = arg_sel_roots & ord_sel_roots
            for part_expr in win_node.args.get("partition_by") or []:
                for root in find_column_equivalence_roots(part_expr, equiv, alias_to_table):
                    if (
                        root in arg_roots
                        or root in cross_table_join_roots
                        or (root[1].upper() in reaggregated_inner_cols and root not in count_avg_group_roots)
                    ):
                        continue
                    if root in specs:
                        specs[root].is_group_key = True

    def _mark_group_node_asymmetric(group_node: Optional[exp.Group]) -> None:
        if not group_node:
            return
        candidates: List[Tuple[str, str]] = []
        for root in find_column_equivalence_roots(group_node, equiv, alias_to_table):
            if root in outer_avg_group_roots:
                continue
            spec = specs.get(root)
            if not spec or not spec.is_group_key or not spec.table_name or not spec.column:
                continue
            if root in grouped_where_eq_roots and len(spec.required) == 1:
                continue
            candidates.append(root)
        if not candidates:
            union_node = ast.find(exp.Union)
            if union_node is not None:
                cte_map: Dict[str, exp.Select] = {}
                for cte in ast.find_all(exp.CTE):
                    cte_sel = cte.this if isinstance(cte.this, exp.Select) else cte.find(exp.Select)
                    if cte.alias and cte_sel:
                        cte_map[cte.alias.upper()] = cte_sel

                def _branch_where_roots(branch_expr: Optional[exp.Expression]) -> List[Tuple[str, str]]:
                    if branch_expr is None:
                        return []
                    b_sel = branch_expr if isinstance(branch_expr, exp.Select) else branch_expr.find(exp.Select)
                    if not b_sel:
                        return []
                    w_node = b_sel.args.get("where")
                    if not w_node:
                        for t_node in b_sel.find_all(exp.Table):
                            t_up = (t_node.name or "").upper()
                            if t_up in cte_map and cte_map[t_up].args.get("where"):
                                w_node = cte_map[t_up].args.get("where")
                                break
                    if not w_node:
                        return []
                    return find_column_equivalence_roots(w_node, equiv, alias_to_table)

                left_w_roots = set(_branch_where_roots(union_node.this))
                right_w_roots = _branch_where_roots(union_node.expression)
                branch_cands = [
                    r for r in right_w_roots
                    if r not in left_w_roots
                    and r in specs
                    and len(specs[r].required) == 1
                    and not specs[r].must_be_unique
                ]
                if branch_cands:
                    chosen_r = branch_cands[-1]
                    specs[chosen_r].is_group_key = True
                    specs[chosen_r].is_asymmetric_group_key = True
            return
        non_single_req = [r for r in candidates if len(specs[r].required) != 1]
        if non_single_req:
            candidates = non_single_req

        sym_tbl = getattr(equiv, "symbol_table", None)
        passing_same_tbl: List[Tuple[str, str]] = []
        for root in candidates:
            spec = specs[root]
            member_tbl_cols: Set[Tuple[str, str]] = set()
            if sym_tbl is not None:
                for a, tn in alias_to_table.items():
                    for c_node in group_node.find_all(exp.Column):
                        if c_node.name and col_key(a, c_node.name) in sym_tbl:
                            if equiv.find(col_key(a, c_node.name)) == root:
                                member_tbl_cols.add((tn.upper(), c_node.name.upper()))
            if not member_tbl_cols:
                col_n = spec.column.name
                root_tables = {
                    tn.upper()
                    for a, tn in alias_to_table.items()
                    if equiv.find(col_key(a, col_n)) == root
                } or {spec.table_name.upper()}
                for rt in root_tables:
                    member_tbl_cols.add((rt, col_n.upper()))
            all_shared_gk = True
            for rt, cn in member_tbl_cols:
                same_tbl_roots = [
                    equiv.find(col_key(a, cn))
                    for a, tn in alias_to_table.items()
                    if tn.upper() == rt
                ]
                if not (same_tbl_roots and all(specs.get(r) and specs[r].is_group_key for r in same_tbl_roots)):
                    all_shared_gk = False
                    break
            if all_shared_gk:
                passing_same_tbl.append(root)

        for root in (passing_same_tbl if passing_same_tbl else candidates):
            specs[root].is_asymmetric_group_key = True

    for comp in ast.find_all((exp.GT, exp.LT, exp.NEQ)):
        l_subq = comp.left if isinstance(comp.left, exp.Subquery) else (comp.left.find(exp.Subquery) if comp.left else None)
        r_subq = comp.right if isinstance(comp.right, exp.Subquery) else (comp.right.find(exp.Subquery) if comp.right else None)
        has_scalar_agg = bool(
            scalar_agg_aliases
            and any(c.name and c.name.upper() in scalar_agg_aliases for c in comp.find_all(exp.Column))
        )
        if (l_subq and l_subq.find(exp.AggFunc)) or (r_subq and r_subq.find(exp.AggFunc)) or has_scalar_agg:
            having_anc = comp.find_ancestor(exp.Having)
            if having_anc:
                sel_anc = having_anc.find_ancestor(exp.Select)
                if sel_anc and sel_anc.args.get("group"):
                    _mark_group_node_asymmetric(sel_anc.args.get("group"))

    if strict_subq_count_aliases:
        for sq in ast.find_all((exp.CTE, exp.Subquery)):
            sub_sel = sq.this if isinstance(sq.this, exp.Select) else sq.find(exp.Select)
            if not sub_sel or not sub_sel.args.get("group"):
                continue
            has_compared_count_alias = any(
                isinstance(e, exp.Alias)
                and e.alias
                and e.alias.upper() in strict_subq_count_aliases
                and (e.find(exp.Count) or e.alias.upper() in count_agg_aliases)
                for e in (sub_sel.expressions or [])
            )
            if not has_compared_count_alias:
                continue
            _mark_group_node_asymmetric(sub_sel.args.get("group"))


def _collect_distinct_count_roots(
    specs: Dict[Tuple[str, str], ColumnSpec], parsed_query: Dict[str, Any],
    equiv: UnionFind, alias_to_table: Dict[str, str], schema: Schema
) -> None:
    """
    Mark ``must_be_unique=True`` on ColumnSpecs for columns inside
    COUNT(DISTINCT col).

    If a column appears inside COUNT(DISTINCT ...), generating duplicate
    values would deflate the count. Marking it unique ensures every
    generated row contributes a distinct value to the aggregate.
    """
    ast = parsed_query.get("ast")
    if not ast:
        return
    pred_types = (
        exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE,
        exp.In, exp.Between, exp.Like, exp.ILike, exp.Is,
    )
    sub_col_names = {
        c.name.upper()
        for sub_node in ast.find_all(exp.Sub)
        for c in sub_node.find_all(exp.Column)
        if c.name
    }
    for node in ast.walk():
        actual = node[0] if isinstance(node, tuple) else node
        if isinstance(actual, exp.Count) and isinstance(actual.this, exp.Distinct):
            parent_alias = actual.find_ancestor(exp.Alias)
            is_subtracted_alias = bool(
                parent_alias
                and parent_alias.alias
                and parent_alias.alias.upper() in sub_col_names
            )
            for col in actual.this.find_all(exp.Column):
                in_cond = False
                curr: Optional[exp.Expression] = col
                while curr and curr is not actual.this:
                    p = curr.parent
                    if not p:
                        break
                    if isinstance(p, (exp.When, exp.If)) and p.this is curr:
                        in_cond = True
                        break
                    if isinstance(p, pred_types):
                        in_cond = True
                        break
                    curr = p
                if in_cond and not is_subtracted_alias:
                    continue
                for root in find_column_equivalence_roots(col, equiv, alias_to_table):
                    spec = specs.setdefault(root, ColumnSpec())
                    if spec.column is None:
                        _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                    spec.must_be_unique = True


# ════════════════════════════════════════════════════════════════
# Helpers: Row count extraction
# ════════════════════════════════════════════════════════════════

def _extract_count_bounds(parsed_query: Dict[str, Any]) -> Tuple[int, Set[int]]:
    """
    Extract `(min_count, forbidden_counts)` from HAVING COUNT predicates
    and outer WHERE/HAVING predicates over subquery COUNT aliases.
    """
    if "_cached_count_bounds" in parsed_query:
        return parsed_query["_cached_count_bounds"]

    min_count = 1
    forbidden_counts: Set[int] = set()
    if not parsed_query.get("has_having") and not parsed_query.get("group_by") and not parsed_query.get("has_group_by"):
        parsed_query["_cached_count_bounds"] = (min_count, forbidden_counts)
        return min_count, forbidden_counts

    ast = parsed_query.get("ast")
    if not ast and parsed_query.get("raw_query"):
        try:
            ast = sqlglot.parse_one(parsed_query.get("raw_query"))
        except Exception:
            ast = None

    def _record_comp(comp: exp.Expression, count_on_left: bool, lit_node: exp.Literal, root_scope: exp.Expression) -> None:
        nonlocal min_count
        if lit_node.is_string or not str(lit_node.this).lstrip("-").isdigit():
            return
        num = int(lit_node.this)
        op_cls = type(comp)
        if not count_on_left:
            flip_map = {
                exp.GT: exp.LT,
                exp.GTE: exp.LTE,
                exp.LT: exp.GT,
                exp.LTE: exp.GTE,
                exp.EQ: exp.EQ,
                exp.NEQ: exp.NEQ,
            }
            op_cls = flip_map.get(op_cls, op_cls)

        not_cnt = 0
        curr = comp.parent
        while curr and curr is not root_scope:
            if isinstance(curr, exp.Not):
                not_cnt += 1
            curr = curr.parent
        if (not_cnt % 2 == 1) ^ bool(comp.args.get("negate")):
            neg_map = {
                exp.GT: exp.LTE,
                exp.GTE: exp.LT,
                exp.LT: exp.GTE,
                exp.LTE: exp.GT,
                exp.EQ: exp.NEQ,
                exp.NEQ: exp.EQ,
            }
            op_cls = neg_map.get(op_cls, op_cls)

        if op_cls is exp.GT:
            min_count = max(min_count, num + 1)
        elif op_cls in (exp.GTE, exp.EQ):
            min_count = max(min_count, num)
        elif op_cls is exp.NEQ:
            if num >= 1:
                forbidden_counts.add(num)
            if num == 1:
                min_count = max(min_count, 2)

    def _record_between(btw: exp.Between, root_scope: exp.Expression) -> None:
        nonlocal min_count
        low_node = btw.args.get("low")
        high_node = btw.args.get("high")
        if not isinstance(low_node, exp.Literal) or low_node.is_string or not str(low_node.this).lstrip("-").isdigit():
            return
        low_num = int(low_node.this)
        high_num = (
            int(high_node.this)
            if (isinstance(high_node, exp.Literal) and not high_node.is_string and str(high_node.this).lstrip("-").isdigit())
            else None
        )
        not_cnt = 0
        curr = btw.parent
        while curr and curr is not root_scope:
            if isinstance(curr, exp.Not):
                not_cnt += 1
            curr = curr.parent
        is_neg = (not_cnt % 2 == 1) ^ bool(btw.args.get("negate"))
        if not is_neg:
            min_count = max(min_count, low_num)
        elif high_num is not None and low_num <= high_num:
            for k in range(max(1, low_num), high_num + 1):
                forbidden_counts.add(k)
            if low_num <= 1 <= high_num:
                min_count = max(min_count, high_num + 1)

    if not ast:
        having_ast = parsed_query.get("having_ast")
        if not having_ast:
            return min_count, forbidden_counts
        for node in having_ast.walk():
            actual = node[0] if isinstance(node, tuple) else node
            if isinstance(actual, (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)):
                if isinstance(actual.left, exp.Count) and isinstance(actual.right, exp.Literal):
                    _record_comp(actual, True, actual.right, having_ast)
                elif isinstance(actual.right, exp.Count) and isinstance(actual.left, exp.Literal):
                    _record_comp(actual, False, actual.left, having_ast)
            elif isinstance(actual, exp.Between) and isinstance(actual.this, exp.Count):
                _record_between(actual, having_ast)
        return min_count, forbidden_counts

    for having_node in ast.find_all(exp.Having):
        for comp in having_node.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)):
            if isinstance(comp.left, exp.Count) and isinstance(comp.right, exp.Literal):
                _record_comp(comp, True, comp.right, having_node)
            elif isinstance(comp.right, exp.Count) and isinstance(comp.left, exp.Literal):
                _record_comp(comp, False, comp.left, having_node)
        for btw in having_node.find_all(exp.Between):
            if isinstance(btw.this, exp.Count):
                _record_between(btw, having_node)

    count_aliases = set()
    for s in ast.find_all(exp.Select):
        for expr in s.expressions:
            if isinstance(expr, exp.Alias) and expr.find(exp.Count):
                count_aliases.add(expr.alias.upper())

    if count_aliases:
        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)):
            l, r = comp.left, comp.right
            if isinstance(l, exp.Column) and l.name.upper() in count_aliases and isinstance(r, exp.Literal):
                _record_comp(comp, True, r, ast)
            elif isinstance(r, exp.Column) and r.name.upper() in count_aliases and isinstance(l, exp.Literal):
                _record_comp(comp, False, l, ast)
        for btw in ast.find_all(exp.Between):
            if isinstance(btw.this, exp.Column) and btw.this.name.upper() in count_aliases:
                _record_between(btw, ast)

    return min_count, forbidden_counts


def _extract_having_row_count(parsed_query: Dict[str, Any]) -> int:
    """
    Extract the minimum row count required to satisfy HAVING COUNT predicates
    and subquery COUNT predicates filtered in outer WHERE clauses.

    For example, ``HAVING COUNT(*) > 3`` requires at least 4 rows per group,
    and ``HAVING COUNT(*) >= 5`` or ``WHERE n >= 2`` (where n = COUNT(*)) requires at least 5 / 2.
    """
    min_count, _ = _extract_count_bounds(parsed_query)
    return min_count


def _has_subquery_inequality(parsed_query: Dict[str, Any]) -> bool:
    """
    Check if the WHERE or HAVING clause contains an inequality comparison
    (>, <, >=, <=, !=) against a subquery or a derived-table/window aggregate alias.

    When present, we need ≥3 rows so that aggregate subqueries or window
    aggregates (e.g. MAX, MIN, AVG) produce non-trivial results that can
    differentiate correct vs. mutant.
    """
    ast = parsed_query.get("ast")
    agg_or_win_aliases: Set[str] = set()
    if ast:
        for sel in ast.find_all(exp.Select):
            for expr in sel.expressions:
                if isinstance(expr, exp.Alias) and expr.alias:
                    if expr.find(exp.Window) or expr.find(exp.AggFunc):
                        agg_or_win_aliases.add(expr.alias.upper())
        if agg_or_win_aliases:
            changed = True
            while changed:
                changed = False
                for sel in ast.find_all(exp.Select):
                    for expr in sel.expressions:
                        if isinstance(expr, exp.Alias) and expr.alias and expr.alias.upper() not in agg_or_win_aliases:
                            if isinstance(expr.this, exp.Column) and expr.this.name.upper() in agg_or_win_aliases:
                                agg_or_win_aliases.add(expr.alias.upper())
                                changed = True

    def _check(ast_node):
        if not ast_node:
            return False
        for node in ast_node.walk():
            actual = node[0] if isinstance(node, tuple) else node
            if isinstance(actual, (exp.GT, exp.LT, exp.GTE, exp.LTE, exp.NEQ)):
                if (
                    isinstance(actual.left, exp.Subquery)
                    or isinstance(actual.right, exp.Subquery)
                    or (actual.left and actual.left.find(exp.Subquery) is not None)
                    or (actual.right and actual.right.find(exp.Subquery) is not None)
                ):
                    return True
                if agg_or_win_aliases:
                    for col in actual.find_all(exp.Column):
                        if col.name.upper() in agg_or_win_aliases:
                            return True
        return False
    return _check(parsed_query.get("where_ast")) or _check(parsed_query.get("having_ast")) or _check(ast)


def _extract_int_from_limit_expr(expr: Any) -> Optional[int]:
    """Safely extract an integer literal (including negative values) from a Limit/Offset AST node."""
    if expr is None:
        return None
    if isinstance(expr, exp.Neg):
        inner = _extract_int_from_limit_expr(expr.this)
        return -inner if inner is not None else None
    if isinstance(expr, exp.Literal):
        try:
            return int(expr.this)
        except (ValueError, TypeError):
            return None
    if hasattr(expr, "expression") and expr.expression is not None:
        return _extract_int_from_limit_expr(expr.expression)
    if hasattr(expr, "this") and expr.this is not None:
        if isinstance(expr.this, exp.Expression):
            return _extract_int_from_limit_expr(expr.this)
        try:
            return int(str(expr.this))
        except (ValueError, TypeError):
            return None
    return None


def _extract_limit_offset_row_count(
    parsed_query: Dict[str, Any],
    include_limit_padding: bool = True,
) -> int:
    """
    Extract minimum row count required for queries with LIMIT and/or OFFSET.

    Rationale:
      If OFFSET=K, a dataset with ≤K rows yields 0 result rows for *both*
      the correct and mutant query, producing a vacuous EQ_EXEC (empty-set
      comparison). To avoid this, we require at least ``offset + limit + 3``
      rows when ``include_limit_padding`` is True (the +3 margin ensures
      non-trivial result sets for LIMIT/OFFSET mutation detection). When
      ``include_limit_padding`` is False (e.g. for DISTINCT / join cardinality
      duplication attacks where extra distinct rows would saturate LIMIT K and
      push duplicate tuples outside the top-K window), only OFFSET contributes
      the minimum prefix count needed before duplication.
    """
    max_req = 1
    ast = parsed_query.get("ast")
    if not ast and parsed_query.get("raw_query"):
        try:
            ast = sqlglot.parse_one(parsed_query.get("raw_query"))
        except Exception:
            ast = None

    if not ast:
        return max_req

    for lim in ast.find_all(exp.Limit):
        lim_val = _extract_int_from_limit_expr(lim)
        if lim_val is not None and lim_val < 0:
            lim_val = None

        off_val = _extract_int_from_limit_expr(lim.args.get("offset")) if lim.args.get("offset") else None

        if off_val is None:
            select_parent = lim.find_ancestor(exp.Select)
            if select_parent and select_parent.args.get("offset"):
                off_val = _extract_int_from_limit_expr(select_parent.args.get("offset"))

        if include_limit_padding:
            if off_val is not None:
                eff_lim = min(lim_val, 10) if lim_val is not None else 2
                max_req = max(max_req, off_val + eff_lim + 3)
            elif lim_val is not None:
                eff_lim = min(lim_val, 10)
                max_req = max(max_req, eff_lim + 3)
        else:
            if off_val is not None:
                if lim_val == 1 and off_val >= 1:
                    max_req = max(max_req, off_val)
                else:
                    max_req = max(max_req, off_val + 1)

    for off in ast.find_all(exp.Offset):
        off_val = _extract_int_from_limit_expr(off)
        if off_val is not None:
            if include_limit_padding:
                max_req = max(max_req, off_val + 5)
            else:
                max_req = max(max_req, off_val + 1)

    return max_req


def _extract_window_offset_row_count(parsed_query: Dict[str, Any]) -> int:
    """
    Extract minimum row count required for offset window functions (LEAD / LAG)
    and ranking window functions (ROW_NUMBER / RANK / DENSE_RANK).

    Rationale:
      In SQL window semantics, ``LEAD(expr, k)`` and ``LAG(expr, k)`` (where offset
      ``k`` defaults to 1) evaluate to NULL on every row of a partition unless the
      partition contains at least ``k + 1`` rows. Likewise, filtering on a ranking
      window function such as ``ROW_NUMBER() >= K`` or ``DENSE_RANK() > K`` requires
      at least ``K`` (or ``K + 1``) rows in a partition.
    """
    max_req = 1
    ast = parsed_query.get("ast")
    if not ast and parsed_query.get("raw_query"):
        try:
            ast = sqlglot.parse_one(parsed_query.get("raw_query"))
        except Exception:
            ast = None

    if not ast:
        return max_req

    for node in ast.find_all((exp.Lead, exp.Lag)):
        off_expr = node.args.get("offset")
        off_val = _extract_int_from_limit_expr(off_expr) if off_expr is not None else 1
        if off_val is None or off_val <= 0:
            off_val = 1
        eff_off = min(off_val, 100000)
        max_req = max(max_req, eff_off + 1)

    cte_ref_aliases: Dict[str, Set[str]] = {}
    for sq_node in ast.find_all((exp.CTE, exp.Subquery)):
        if sq_node.alias:
            sq_up = sq_node.alias.upper()
            cte_ref_aliases.setdefault(sq_up, {sq_up}).add(sq_up)
    for t_ref in ast.find_all(exp.Table):
        t_name_up = (t_ref.name or "").upper()
        if t_name_up in cte_ref_aliases and t_ref.alias:
            cte_ref_aliases[t_name_up].add(t_ref.alias.upper())

    def _select_scope_quals(sel_node: Optional[exp.Select]) -> Set[str]:
        if sel_node is not None and isinstance(sel_node.parent, (exp.CTE, exp.Subquery)) and sel_node.parent.alias:
            sq_up = sel_node.parent.alias.upper()
            return set(cte_ref_aliases.get(sq_up, {sq_up}))
        return {""}

    scoped_rank_aliases: Set[Tuple[str, str]] = set()
    scoped_non_rank_aliases: Set[Tuple[str, str]] = set()
    for win_node in ast.find_all(exp.Window):
        spec = win_node.args.get("spec")
        if isinstance(spec, exp.WindowSpec):
            start_val = _extract_int_from_limit_expr(spec.args.get("start"))
            end_val = _extract_int_from_limit_expr(spec.args.get("end"))
            k_pre = start_val if (start_val is not None and start_val > 0) else 0
            k_fol = end_val if (end_val is not None and end_val > 0) else 0
            if k_pre > 0 or k_fol > 0:
                max_req = max(max_req, min(k_pre + k_fol + 1, 10))

        fn = win_node.this
        fn_name = (fn.name if isinstance(fn, exp.Anonymous) else (fn.key if fn else "")).upper()
        is_rank_fn = isinstance(fn, (exp.RowNumber, exp.Rank, exp.DenseRank)) or fn_name in (
            "ROW_NUMBER", "RANK", "DENSE_RANK"
        )
        if isinstance(win_node.parent, exp.Alias) and win_node.parent.alias:
            enc_sel = win_node.find_ancestor(exp.Select)
            col_up = win_node.parent.alias.upper()
            for q_up in _select_scope_quals(enc_sel):
                if is_rank_fn:
                    scoped_rank_aliases.add((q_up, col_up))
                else:
                    scoped_non_rank_aliases.add((q_up, col_up))

    def _is_scoped_rank_col(col_node: exp.Column) -> bool:
        c_name = (col_node.name or "").upper()
        if not c_name:
            return False
        c_tbl = (col_node.table or "").upper()
        if c_tbl:
            return (c_tbl, c_name) in scoped_rank_aliases
        enc_sel = col_node.find_ancestor(exp.Select)
        src_quals: Set[str] = {""}
        if enc_sel is not None:
            for src in enc_sel.find_all((exp.Table, exp.Subquery)):
                if src.find_ancestor(exp.Select) is enc_sel:
                    if src.alias:
                        src_quals.add(src.alias.upper())
                    if isinstance(src, exp.Table) and src.name:
                        src_quals.add(src.name.upper())
        has_rank = any((sq, c_name) in scoped_rank_aliases for sq in src_quals)
        has_non_rank = any((sq, c_name) in scoped_non_rank_aliases for sq in src_quals)
        return has_rank and not has_non_rank

    if scoped_rank_aliases:
        changed_rank = True
        while changed_rank:
            changed_rank = False
            for sel_node in ast.find_all(exp.Select):
                quals = _select_scope_quals(sel_node)
                for expr in sel_node.expressions or []:
                    if (
                        isinstance(expr, exp.Alias)
                        and expr.alias
                        and isinstance(expr.this, exp.Column)
                        and _is_scoped_rank_col(expr.this)
                    ):
                        a_up = expr.alias.upper()
                        for q_up in quals:
                            if (q_up, a_up) not in scoped_rank_aliases:
                                scoped_rank_aliases.add((q_up, a_up))
                                changed_rank = True

    def _is_rank_expr(node: Optional[exp.Expression]) -> bool:
        curr = node
        while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
            curr = curr.this
        if isinstance(curr, exp.Column):
            return _is_scoped_rank_col(curr)
        if isinstance(curr, exp.Window):
            fn = curr.this
            fn_name = (fn.name if isinstance(fn, exp.Anonymous) else (fn.key if fn else "")).upper()
            return isinstance(fn, (exp.RowNumber, exp.Rank, exp.DenseRank)) or fn_name in (
                "ROW_NUMBER", "RANK", "DENSE_RANK"
            )
        return False

    for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
        rank_on_left = _is_rank_expr(comp.left)
        rank_on_right = _is_rank_expr(comp.right)
        if not rank_on_left and not rank_on_right:
            continue
        lit_side = comp.right if rank_on_left else comp.left
        k_val = _extract_int_from_limit_expr(lit_side)
        if k_val is None:
            continue
        op_cls = type(comp)
        if not rank_on_left:
            flip_map = {
                exp.GT: exp.LT,
                exp.GTE: exp.LTE,
                exp.LT: exp.GT,
                exp.LTE: exp.GTE,
                exp.EQ: exp.EQ,
            }
            op_cls = flip_map.get(op_cls, op_cls)
        not_cnt = 0
        curr_p = comp.parent
        while curr_p:
            if isinstance(curr_p, exp.Not):
                not_cnt += 1
            curr_p = curr_p.parent
        if (not_cnt % 2 == 1) ^ bool(comp.args.get("negate")):
            neg_map = {
                exp.GT: exp.LTE,
                exp.GTE: exp.LT,
                exp.LT: exp.GTE,
                exp.LTE: exp.GT,
            }
            op_cls = neg_map.get(op_cls, op_cls)
        if op_cls in (exp.GTE, exp.EQ) and k_val > 0:
            max_req = max(max_req, min(k_val, 100000))
        elif op_cls is exp.GT and k_val >= 0:
            max_req = max(max_req, min(k_val + 1, 100000))

    for btw in ast.find_all(exp.Between):
        if not _is_rank_expr(btw.this):
            continue
        not_cnt = 0
        curr_p = btw.parent
        while curr_p:
            if isinstance(curr_p, exp.Not):
                not_cnt += 1
            curr_p = curr_p.parent
        if (not_cnt % 2 == 1) ^ bool(btw.args.get("negate")):
            continue
        low_val = _extract_int_from_limit_expr(btw.args.get("low"))
        if low_val is not None and low_val > 0:
            max_req = max(max_req, min(low_val, 100000))

    return max_req


# ════════════════════════════════════════════════════════════════
# Helpers: NOT IN root extraction
# ════════════════════════════════════════════════════════════════

def extract_not_in_roots(
    parsed_query: Dict[str, Any], equiv: UnionFind, alias_to_table: Dict[str, str]
) -> Set[Tuple[str, str]]:
    """
    Extract equivalence class roots for columns used in NOT IN (subquery).

    These roots are used in Phase 4 to generate unmatched parent rows —
    rows whose join/FK column values deliberately do NOT appear in the
    subquery result, enabling detection of NOT IN → IN mutations.
    """
    not_in_roots: Set[Tuple[str, str]] = set()
    where_ast = parsed_query.get("where_ast")
    if not where_ast:
        return not_in_roots
    for node in where_ast.walk():
        actual = node[0] if isinstance(node, tuple) else node
        if isinstance(actual, exp.Not) and isinstance(actual.this, exp.In):
            for root in find_column_equivalence_roots(actual.this.this, equiv, alias_to_table):
                not_in_roots.add(root)
    return not_in_roots


# ════════════════════════════════════════════════════════════════
# Main entry point: analyze_constraints_and_cardinality
# ════════════════════════════════════════════════════════════════

def analyze_constraints_and_cardinality(
    schema: Schema, parsed_query: Dict[str, Any],
    equiv: UnionFind, alias_to_table: Dict[str, str],
    null_injections: Optional[List[Tuple[str, str]]],
    value_injections: Optional[Dict[Tuple[str, str], Any]],
    include_limit_padding: bool = True,
) -> Tuple[Dict[Tuple[str, str], ColumnSpec], int]:
    """
    Phase 1: Perform single-pass query analysis for column specs AND cardinality.

    Performs a unified single pass over the schema DDL and parsed query AST to:
      1. Build one ColumnSpec per equivalence class root (domain constraints).
      2. Solve complex multi-variable arithmetic constraints via Z3 SMT solver.
      3. Compute minimum dataset cardinality (row count) required for HAVING COUNT,
         LIMIT/OFFSET, and aggregate subquery satisfaction.

    Args:
        schema:           Relational schema.
        parsed_query:     Parsed query dict.
        equiv:            Union-find from Phase 0.
        alias_to_table:   Alias → table name mapping from Phase 0.
        null_injections:  List of (table, column) pairs to force NULL.
        value_injections: Dict mapping (table, column) → specific value(s) to inject.

    Returns:
        specs:          Dict mapping equivalence class root → ColumnSpec.
        min_row_count:  Minimum number of rows every table should generate.
    """
    specs: Dict[Tuple[str, str], ColumnSpec] = {}

    # ── Sub-step 1: Schema constraints ──
    # For every column of every target table, create/update the ColumnSpec for
    # its equivalence class root with PK/UNIQUE, data type, VARCHAR limit,
    # and CHECK constraint expressions from the DDL.
    root_non_temporal_cols: Dict[Tuple[str, str], Tuple[Any, str]] = {}
    for alias, t_name in alias_to_table.items():
        table_key = schema.find_table(t_name)
        if not table_key:
            continue
        for col in schema.tables[table_key].columns:
            root = equiv.find(col_key(alias, col.name))
            spec = specs.setdefault(root, ColumnSpec())
            spec.must_be_unique = spec.must_be_unique or col.is_primary_key or col.is_unique
            spec.is_temporal = spec.is_temporal or col.is_temporal
            if not col.is_temporal and root not in root_non_temporal_cols:
                root_non_temporal_cols[root] = (col, table_key)

            is_int_pk = col.is_primary_key and "int" in (col.data_type or "").lower()
            current_is_int_pk = (
                spec.column is not None
                and spec.column.is_primary_key
                and "int" in (spec.data_type or "").lower()
            )

            if spec.column is None or not spec.data_type:
                spec.column = col
                spec.data_type = col.data_type
                spec.table_name = table_key
            elif is_int_pk and not current_is_int_pk:
                spec.column = col
                spec.data_type = col.data_type
                spec.table_name = table_key
            elif "int" in (col.data_type or "").lower() and any(t in (spec.data_type or "").lower() for t in ("char", "text")):
                spec.column = col
                spec.data_type = col.data_type
                spec.table_name = table_key
            elif col.is_primary_key and not (spec.column and spec.column.is_primary_key):
                spec.column = col
                spec.data_type = col.data_type
                spec.table_name = table_key
            # Accumulate char limit (minimum across equivalence class)
            col_limit = _parse_char_limit(col.data_type)
            if col_limit is not None:
                spec.char_limit = min(spec.char_limit, col_limit) if spec.char_limit is not None else col_limit
            # Accumulate CHECK constraints
            checks = get_check_constraints_for_column(schema, table_key, col.name)
            for cc in checks:
                if cc not in spec.check_exprs:
                    spec.check_exprs.append(cc)
            for fk in schema.tables[table_key].foreign_keys:
                if fk.column_name.upper() == col.name.upper():
                    parent_t = schema.find_table(fk.reference_table)
                    if parent_t:
                        parent_checks = get_check_constraints_for_column(schema, parent_t, fk.reference_column)
                        for cc in parent_checks:
                            if cc not in spec.check_exprs:
                                spec.check_exprs.append(cc)

    # ── Sub-step 2: Query predicates (WHERE / HAVING literals) ──
    # Each literal is resolved to its equivalence class root, then applied
    # to the corresponding ColumnSpec via _apply_literal_to_spec.
    # For SUBSTRING/SUBSTR equality/IN predicates (with start > 1 or multiple slices
    # on the same equivalence class), compatible character-slice constraints are
    # merged into composite strings so all slice predicates are jointly satisfied.
    literals_by_root: Dict[Tuple[str, str], List[dict]] = {}
    for literal in parsed_query.get("where_literals", []):
        root = _resolve_literal_root(literal, equiv, alias_to_table, schema)
        literals_by_root.setdefault(root, []).append(literal)

    ast = parsed_query.get("ast")
    ast_substr_slices_by_root: Dict[Tuple[str, str], List[Tuple[int, Optional[int]]]] = {}
    if ast:
        for sub_node in ast.find_all((exp.Substring, exp.Anonymous)):
            sub_meta = _extract_substring_meta(sub_node)
            if not sub_meta or sub_meta[0] < 1:
                continue
            target_expr = (
                sub_node.this
                if isinstance(sub_node, exp.Substring)
                else (sub_node.expressions[0] if getattr(sub_node, "expressions", None) else None)
            )
            if target_expr is None:
                continue
            cols_in_sub = list(target_expr.find_all(exp.Column))
            if len(cols_in_sub) != 1:
                continue
            col_node = cols_in_sub[0]
            enc_sel = sub_node.find_ancestor(exp.Select)
            scope_tables = [
                t.alias or t.name
                for t in (enc_sel.find_all(exp.Table) if enc_sel else [])
                if t.find_ancestor(exp.Select) is enc_sel and (t.alias or t.name)
            ]
            sub_root = _resolve_literal_root(
                {"table": col_node.table, "column": col_node.name, "scope_tables": scope_tables},
                equiv,
                alias_to_table,
                schema,
            )
            slice_list = ast_substr_slices_by_root.setdefault(sub_root, [])
            slice_pair = (int(sub_meta[0]), int(sub_meta[1]) if sub_meta[1] is not None else None)
            if slice_pair not in slice_list:
                slice_list.append(slice_pair)

    for root, root_lits in literals_by_root.items():
        spec = specs.setdefault(root, ColumnSpec())
        if spec.column is None:
            _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
        if spec.is_temporal and root in root_non_temporal_cols:
            has_raw_non_date_lit = any(
                not lit.get("is_temporal_expr")
                and not lit.get("strftime_format")
                and lit.get("value") not in (None, "NULL")
                and not re.match(r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?$", str(lit.get("value")).strip())
                and str(lit.get("value")).strip().lower() != "now"
                and not (isinstance(lit.get("value"), str) and ":" in lit["value"] and "-" not in lit["value"])
                for lit in root_lits
            )
            if has_raw_non_date_lit:
                spec.is_temporal = False
                if spec.column is not None and spec.column.is_temporal:
                    nt_col, nt_table = root_non_temporal_cols[root]
                    spec.column = nt_col
                    spec.data_type = nt_col.data_type
                    spec.table_name = nt_table

        length_lits = [
            lit for lit in root_lits
            if lit.get("is_length_expr") and lit.get("value") != "NULL"
        ]
        other_lits = [lit for lit in root_lits if lit not in length_lits]

        substr_eq_lits = [
            lit for lit in other_lits
            if lit.get("substr_start") is not None
            and int(lit["substr_start"]) >= 1
            and lit.get("operator", "EQ").upper() in ("EQ", "IN")
            and lit.get("value") != "NULL"
        ]
        substr_neq_lits = [
            lit for lit in other_lits
            if lit.get("substr_start") is not None
            and int(lit["substr_start"]) > 1
            and lit.get("operator", "EQ").upper() in ("NEQ", "NOT IN", "GT", "GTE")
            and lit.get("value") != "NULL"
        ]
        ast_slices = ast_substr_slices_by_root.get(root, [])
        has_extra_ast_slice = False
        if substr_eq_lits and ast_slices:
            covered_positions: Set[int] = set()
            for lit in substr_eq_lits:
                st_p = int(lit["substr_start"])
                ln_p = lit.get("substr_length")
                sv = str(lit["value"])
                if ln_p is not None and int(ln_p) >= 0:
                    sv = sv[: int(ln_p)]
                covered_positions.update(range(st_p - 1, st_p - 1 + len(sv)))
            for s_pos, s_len in ast_slices:
                eff_len = s_len if (s_len is not None and s_len > 0) else 2
                if any(pos not in covered_positions for pos in range(s_pos - 1, s_pos - 1 + eff_len)):
                    has_extra_ast_slice = True
                    break

        use_substr_synthesis = (
            len(substr_eq_lits) > 1
            or (len(substr_eq_lits) == 1 and int(substr_eq_lits[0]["substr_start"]) > 1)
            or has_extra_ast_slice
        )

        if use_substr_synthesis:
            char_maps: List[Dict[int, str]] = []
            for lit in substr_eq_lits:
                start_pos = int(lit["substr_start"])
                sub_len = lit.get("substr_length")
                s_val = str(lit["value"])
                if sub_len is not None and int(sub_len) >= 0:
                    s_val = s_val[:int(sub_len)]
                slice_map = {(start_pos - 1) + k: ch for k, ch in enumerate(s_val)}
                if not char_maps:
                    char_maps.append(slice_map)
                else:
                    merged_any = False
                    for cmap in char_maps:
                        if all(pos not in cmap or cmap[pos] == ch for pos, ch in slice_map.items()):
                            cmap.update(slice_map)
                            merged_any = True
                    if not merged_any:
                        new_map = {
                            pos: ch for pos, ch in char_maps[0].items()
                            if pos not in slice_map
                        }
                        new_map.update(slice_map)
                        char_maps.append(new_map)

            if has_extra_ast_slice:
                for cmap in char_maps:
                    for s_pos, s_len in ast_slices:
                        eff_len = s_len if (s_len is not None and s_len > 0) else 2
                        free_pos = [pos for pos in range(s_pos - 1, s_pos - 1 + eff_len) if pos not in cmap]
                        if free_pos:
                            tok = f"{1:0{len(free_pos)}d}"[-len(free_pos):]
                            for idx_p, pos in enumerate(free_pos):
                                cmap[pos] = tok[idx_p]

            for cmap in char_maps:
                if not cmap:
                    synthesized = ""
                else:
                    max_idx = max(cmap.keys())
                    synthesized = "".join(cmap.get(i, "_") for i in range(max_idx + 1))
                if synthesized not in spec.required:
                    spec.required.append(synthesized)

            ordered_other_lits = sorted(
                [lit for lit in other_lits if lit not in substr_eq_lits and lit not in substr_neq_lits],
                key=lambda l: 1 if (l.get("operator") or "").upper() in ("LIKE", "ILIKE") else 0,
            )
            for lit in ordered_other_lits:
                _apply_literal_to_spec(spec, lit)
        else:
            ordered_other_lits = sorted(
                [lit for lit in other_lits if lit not in substr_neq_lits],
                key=lambda l: 1 if (l.get("operator") or "").upper() in ("LIKE", "ILIKE") else 0,
            )
            for lit in ordered_other_lits:
                _apply_literal_to_spec(spec, lit)

        if substr_neq_lits and not substr_eq_lits:
            for lit in substr_neq_lits:
                st_pos = int(lit["substr_start"])
                sub_len = lit.get("substr_length")
                forbid_s = str(lit["value"])
                eff_len = int(sub_len) if (sub_len is not None and int(sub_len) > 0) else max(1, len(forbid_s))
                alt_ch = "z" if (not forbid_s or forbid_s[0] != "z") else "y"
                prefix = str(synthesize_string_of_length(spec.column, st_pos - 1, override_limit=spec.char_limit))
                synthesized = prefix + (alt_ch * eff_len)
                if spec.char_limit is not None and len(synthesized) > spec.char_limit:
                    synthesized = synthesized[: spec.char_limit]
                if synthesized not in spec.required:
                    spec.required.append(synthesized)

        if length_lits:
            target_lens, min_len, _, _ = _resolve_target_lengths(length_lits)
            non_null_reqs = [rv for rv in spec.required if rv is not None]
            if non_null_reqs and min_len is not None:
                for idx_r, rv in enumerate(spec.required):
                    if isinstance(rv, str) and len(rv) < min_len:
                        pad = str(synthesize_string_of_length(spec.column, min_len - len(rv)))
                        spec.required[idx_r] = (rv + pad)[:min_len]
            elif not non_null_reqs:
                for t_len in target_lens:
                    syn_val = synthesize_string_of_length(spec.column, t_len, override_limit=spec.char_limit)
                    if syn_val not in spec.required:
                        spec.required.append(syn_val)

        _apply_single_column_numeric_check_bounds(spec)

    for spec in specs.values():
        _apply_single_column_numeric_check_bounds(spec)

    # Synchronize compatible pure-range bounds (lower/upper without explicit required values)
    # across sibling aliases of the same table so that rows inserted for one alias do not
    # violate range filters or corrupt idempotent aggregates (AVG / geometric mean / MIN / MAX)
    # on another alias of the same table.
    table_to_aliases: Dict[str, List[str]] = {}
    for alias, t_name in alias_to_table.items():
        t_key = schema.find_table(t_name)
        if t_key:
            table_to_aliases.setdefault(t_key, []).append(alias)
    for t_key, t_aliases in table_to_aliases.items():
        if len(t_aliases) <= 1:
            continue
        for col in schema.tables[t_key].columns:
            sib_roots = []
            for a in t_aliases:
                r = equiv.find(col_key(a, col.name))
                if r not in sib_roots:
                    sib_roots.append(r)
            if len(sib_roots) <= 1:
                continue
            range_only_specs = [
                specs[r] for r in sib_roots
                if r in specs and not specs[r].required and not specs[r].disallowed
            ]
            if len(range_only_specs) == len(sib_roots) and any(
                s.lower is not None or s.upper is not None for s in range_only_specs
            ):
                merged_low = None
                merged_up = None
                for s in range_only_specs:
                    if s.lower is not None:
                        merged_low = safe_max(merged_low, s.lower) if merged_low is not None else s.lower
                    if s.upper is not None:
                        merged_up = safe_min(merged_up, s.upper) if merged_up is not None else s.upper
                range_ok = True
                if merged_low is not None and merged_up is not None:
                    try:
                        if float(merged_low) >= float(merged_up):
                            range_ok = False
                    except (ValueError, TypeError):
                        if str(merged_low) >= str(merged_up):
                            range_ok = False
                if range_ok:
                    merged_low_ge_1000 = False
                    if merged_low is not None:
                        try:
                            merged_low_ge_1000 = float(merged_low) >= 1000.0
                        except (ValueError, TypeError):
                            merged_low_ge_1000 = False
                    for s in range_only_specs:
                        if merged_low is not None and (s.lower is not None or merged_low_ge_1000):
                            s.lower = merged_low
                        if merged_up is not None and s.upper is not None:
                            s.upper = merged_up

    # ── Sub-step 2a: Intra-table and inter-table column comparisons (e.g. colA > colB, BETWEEN) ──
    ast = parsed_query.get("ast")
    if ast:
        def _resolve_col_alias_in_scope(col_node: exp.Column) -> str:
            col_t = (col_node.table or "").upper()
            if col_t and col_t in alias_to_table:
                return col_t
            is_same_col_eq = (
                isinstance(col_node.parent, exp.EQ)
                and isinstance(col_node.parent.left, exp.Column)
                and isinstance(col_node.parent.right, exp.Column)
                and col_node.parent.left.name.upper() == col_node.parent.right.name.upper()
            )
            if col_t and not is_same_col_eq:
                target_sq_names = {col_t}
                for t_ref in ast.find_all(exp.Table):
                    if (t_ref.alias or "").upper() == col_t and t_ref.name:
                        target_sq_names.add(t_ref.name.upper())
                for sq in ast.find_all((exp.Subquery, exp.CTE)):
                    if (sq.alias or "").upper() in target_sq_names:
                        for t_node in sq.find_all(exp.Table):
                            eff_a = (t_node.alias or t_node.name or "").upper()
                            st = schema.find_table(t_node.name)
                            if eff_a in alias_to_table and st and schema.find_column(st, col_node.name):
                                return eff_a
                        break
                return col_t
            if not col_t:
                enc_sel = col_node.find_ancestor(exp.Select)
                if enc_sel:
                    for t_node in enc_sel.find_all(exp.Table):
                        if t_node.find_ancestor(exp.Select) is enc_sel:
                            eff_a = (t_node.alias or t_node.name or "").upper()
                            st = schema.find_table(t_node.name)
                            if eff_a in alias_to_table and st and schema.find_column(st, col_node.name):
                                return eff_a
                    for t_node in enc_sel.find_all(exp.Table):
                        eff_a = (t_node.alias or t_node.name or "").upper()
                        st = schema.find_table(t_node.name)
                        if eff_a in alias_to_table and st and schema.find_column(st, col_node.name):
                            return eff_a
            for a, tn in alias_to_table.items():
                st = schema.find_table(tn)
                if st and schema.find_column(st, col_node.name):
                    return a.upper()
            return col_t

        # Synthesize canonical delimiter-separated values for unconstrained TEXT columns
        # searched via INSTR / STRPOS / POSITION / CHARINDEX so delimiter searches succeed
        # (INSTR(col, delim) > 0) and delimiter-bounded SUBSTRING slices are non-empty.
        delims_by_root: Dict[Tuple[str, str], List[str]] = {}
        for pos_node in ast.find_all((exp.StrPosition, exp.Anonymous)):
            target_expr: Optional[exp.Expression] = None
            substr_expr: Optional[exp.Expression] = None
            if isinstance(pos_node, exp.StrPosition):
                target_expr = pos_node.this
                substr_expr = pos_node.args.get("substr")
            elif isinstance(pos_node, exp.Anonymous):
                fn_lower = (pos_node.name or "").lower()
                exprs = pos_node.expressions or []
                if fn_lower in ("instr", "strpos") and len(exprs) >= 2:
                    target_expr, substr_expr = exprs[0], exprs[1]
                elif fn_lower == "charindex" and len(exprs) >= 2:
                    substr_expr, target_expr = exprs[0], exprs[1]

            if target_expr is None or not isinstance(substr_expr, exp.Literal):
                continue
            delim_str = str(substr_expr.name)
            if not delim_str:
                continue
            col_node = target_expr if isinstance(target_expr, exp.Column) else target_expr.find(exp.Column)
            if col_node is None:
                continue
            col_alias = _resolve_col_alias_in_scope(col_node)
            if not col_alias or col_alias not in alias_to_table:
                continue
            root = equiv.find(col_key(col_alias, col_node.name))
            root_delims = delims_by_root.setdefault(root, [])
            if delim_str not in root_delims:
                root_delims.append(delim_str)

        for root, root_delims in delims_by_root.items():
            spec = specs.setdefault(root, ColumnSpec())
            if spec.column is None:
                _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
            if (
                spec.column is not None
                and spec.column.is_text
                and not spec.is_temporal
                and not spec.required
                and spec.lower is None
                and spec.upper is None
            ):
                token_pool = [
                    t for t in ("12", "34", "56", "78", "91", "23", "45", "67")
                    if all(d not in t and t not in d for d in root_delims)
                ]
                if len(token_pool) < len(root_delims) + 1:
                    token_pool = ["12", "34", "56", "78", "91", "23", "45", "67"]
                parts: List[str] = [token_pool[0]]
                for idx, d in enumerate(root_delims):
                    parts.append(d)
                    parts.append(token_pool[(idx + 1) % len(token_pool)])
                synthesized_delim_val = "".join(parts)
                if spec.char_limit is not None and len(synthesized_delim_val) > spec.char_limit:
                    short_parts = ["1"]
                    for idx, d in enumerate(root_delims):
                        short_parts.append(d)
                        short_parts.append(str((idx + 2) % 9 or 2))
                    synthesized_delim_val = "".join(short_parts)[: spec.char_limit]
                if synthesized_delim_val:
                    spec.required.append(synthesized_delim_val)

        col_comparisons = []
        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)):
            l, r = comp.left, comp.right
            if isinstance(l, exp.Column) and isinstance(r, exp.Column):
                col_comparisons.append((comp, comp, l, r))

        for btw in ast.find_all(exp.Between):
            c_node = btw.this
            while isinstance(c_node, (exp.Cast, exp.TryCast, exp.Paren)):
                c_node = c_node.this
            low_node = btw.args.get("low")
            high_node = btw.args.get("high")
            if isinstance(c_node, exp.Column):
                if isinstance(low_node, exp.Column):
                    syn_gte = exp.GTE(this=c_node.copy(), expression=low_node.copy())
                    col_comparisons.append((btw, syn_gte, c_node, low_node))
                if isinstance(high_node, exp.Column):
                    syn_lte = exp.LTE(this=c_node.copy(), expression=high_node.copy())
                    col_comparisons.append((btw, syn_lte, c_node, high_node))
                if isinstance(low_node, exp.Column) and isinstance(high_node, exp.Column):
                    syn_low_high = exp.LTE(this=low_node.copy(), expression=high_node.copy())
                    col_comparisons.append((btw, syn_low_high, low_node, high_node))

        for ctx_node, comp, l, r in col_comparisons:
            lt = _resolve_col_alias_in_scope(l)
            rt = _resolve_col_alias_in_scope(r)
            curr = ctx_node
            is_not_exists = False
            not_count = 0
            while curr.parent:
                if isinstance(curr.parent, exp.Not):
                    not_count += 1
                if isinstance(curr.parent, exp.Exists) and curr.parent.parent and isinstance(curr.parent.parent, exp.Not):
                    is_not_exists = True
                    break
                curr = curr.parent

            if lt and rt and lt == rt:
                if is_not_exists:
                    # Negate the comparison for any sibling aliases of the same table
                    neg_map = {
                        exp.GT: exp.LTE,
                        exp.GTE: exp.LT,
                        exp.LT: exp.GTE,
                        exp.LTE: exp.GT,
                        exp.EQ: exp.NEQ,
                        exp.NEQ: exp.EQ,
                    }
                    neg_cls = neg_map.get(type(comp), exp.LTE)
                    neg_expr = neg_cls(
                        this=exp.Column(this=exp.Identifier(this=l.name)),
                        expression=exp.Column(this=exp.Identifier(this=r.name)),
                    )
                    resolved_t = None
                    subq_anc = ctx_node.find_ancestor(exp.Exists, exp.Subquery, exp.Select)
                    if subq_anc:
                        for t_node in subq_anc.find_all(exp.Table):
                            if (t_node.alias or t_node.name).upper() == lt:
                                resolved_t = schema.find_table(t_node.name)
                                break
                    if resolved_t:
                        neq_excluded_aliases: Set[str] = set()
                        if subq_anc:
                            for neq_node in subq_anc.find_all(exp.NEQ):
                                if isinstance(neq_node.left, exp.Column) and isinstance(neq_node.right, exp.Column):
                                    nl_a = _resolve_col_alias_in_scope(neq_node.left)
                                    nr_a = _resolve_col_alias_in_scope(neq_node.right)
                                    if nl_a == lt and nr_a != lt:
                                        neq_excluded_aliases.add(nr_a)
                                    elif nr_a == lt and nl_a != lt:
                                        neq_excluded_aliases.add(nl_a)
                        sib_aliases = [
                            a for a, tn in alias_to_table.items()
                            if schema.find_table(tn) == resolved_t and a != lt
                        ]
                        non_excluded_sibs = [a for a in sib_aliases if a.upper() not in neq_excluded_aliases]
                        target_sibs = non_excluded_sibs if non_excluded_sibs else sib_aliases
                        for a in target_sibs:
                            for col_n in (l.name, r.name):
                                root_sib = equiv.find(col_key(a, col_n))
                                spec_sib = specs.setdefault(root_sib, ColumnSpec())
                                if spec_sib.column is None:
                                    _fill_column_metadata(spec_sib, root_sib, equiv, alias_to_table, schema)
                                cc = {"column": col_n, "expression": neg_expr}
                                if cc not in spec_sib.check_exprs:
                                    spec_sib.check_exprs.append(cc)
                elif lt in alias_to_table and (not_count % 2 == 0):
                    root_l = equiv.find(col_key(lt, l.name))
                    spec_l = specs.setdefault(root_l, ColumnSpec())
                    if spec_l.column is None:
                        _fill_column_metadata(spec_l, root_l, equiv, alias_to_table, schema)
                    root_r = equiv.find(col_key(rt, r.name))
                    spec_r = specs.setdefault(root_r, ColumnSpec())
                    if spec_r.column is None:
                        _fill_column_metadata(spec_r, root_r, equiv, alias_to_table, schema)
                    cc_l = {"column": l.name, "expression": comp}
                    if cc_l not in spec_l.check_exprs:
                        spec_l.check_exprs.append(cc_l)
                    cc_r = {"column": r.name, "expression": comp}
                    if cc_r not in spec_r.check_exprs:
                        spec_r.check_exprs.append(cc_r)
                    if isinstance(comp, (exp.LT, exp.LTE)):
                        if spec_r.upper is not None:
                            spec_l.upper = safe_min(spec_l.upper, spec_r.upper)
                        if spec_l.lower is not None:
                            spec_r.lower = safe_max(spec_r.lower, spec_l.lower)
                    elif isinstance(comp, (exp.GT, exp.GTE)):
                        if spec_r.lower is not None:
                            spec_l.lower = safe_max(spec_l.lower, spec_r.lower)
                        if spec_l.upper is not None:
                            spec_r.upper = safe_min(spec_r.upper, spec_l.upper)

            if (
                not is_not_exists
                and (not_count % 2 == 0)
                and lt in alias_to_table
                and rt in alias_to_table
                and ctx_node.find_ancestor((exp.Where, exp.Having, exp.Join)) is not None
                and ctx_node.find_ancestor(exp.Case) is None
                and isinstance(comp, (exp.LT, exp.LTE, exp.GT, exp.GTE, exp.NEQ))
            ):
                root_l = equiv.find(col_key(lt, l.name))
                root_r = equiv.find(col_key(rt, r.name))
                if root_l != root_r:
                    spec_l = specs.setdefault(root_l, ColumnSpec())
                    if spec_l.column is None:
                        _fill_column_metadata(spec_l, root_l, equiv, alias_to_table, schema)
                    spec_r = specs.setdefault(root_r, ColumnSpec())
                    if spec_r.column is None:
                        _fill_column_metadata(spec_r, root_r, equiv, alias_to_table, schema)
                    op_pair_map = {
                        exp.LT: ("LT", "GT"),
                        exp.LTE: ("LTE", "GTE"),
                        exp.GT: ("GT", "LT"),
                        exp.GTE: ("GTE", "LTE"),
                        exp.NEQ: ("NEQ", "NEQ"),
                    }
                    op_l, op_r = op_pair_map[type(comp)]
                    if (op_l, root_r) not in spec_l.col_bounds:
                        spec_l.col_bounds.append((op_l, root_r))
                    if (op_r, root_l) not in spec_r.col_bounds:
                        spec_r.col_bounds.append((op_r, root_l))

        # Transitive closure for sandwich bounds (e.g. start_date <= purchase_date <= end_date)
        for mid_root, mid_spec in list(specs.items()):
            low_bounds = [(op, r) for op, r in mid_spec.col_bounds if op in ("GT", "GTE")]
            high_bounds = [(op, r) for op, r in mid_spec.col_bounds if op in ("LT", "LTE")]
            for op_low, r_low in low_bounds:
                for op_high, r_high in high_bounds:
                    if r_low == r_high:
                        continue
                    strict = (op_low == "GT" or op_high == "LT")
                    fwd_op = "LT" if strict else "LTE"
                    rev_op = "GT" if strict else "GTE"
                    spec_low = specs.setdefault(r_low, ColumnSpec())
                    if spec_low.column is None:
                        _fill_column_metadata(spec_low, r_low, equiv, alias_to_table, schema)
                    spec_high = specs.setdefault(r_high, ColumnSpec())
                    if spec_high.column is None:
                        _fill_column_metadata(spec_high, r_high, equiv, alias_to_table, schema)
                    if (fwd_op, r_high) not in spec_low.col_bounds:
                        spec_low.col_bounds.append((fwd_op, r_high))
                    if (rev_op, r_low) not in spec_high.col_bounds:
                        spec_high.col_bounds.append((rev_op, r_low))
                    if r_low[0] == r_high[0] and spec_low.column and spec_high.column:
                        trans_cls = exp.LT if strict else exp.LTE
                        trans_expr = trans_cls(
                            this=exp.Column(this=spec_low.column.name),
                            expression=exp.Column(this=spec_high.column.name),
                        )
                        cc_low = {"column": spec_low.column.name, "expression": trans_expr}
                        if cc_low not in spec_low.check_exprs:
                            spec_low.check_exprs.append(cc_low)
                        cc_high = {"column": spec_high.column.name, "expression": trans_expr}
                        if cc_high not in spec_high.check_exprs:
                            spec_high.check_exprs.append(cc_high)

    # ── Sub-step 2c: Aggregate join constraints (columns equated to subquery COUNT) ──
    for join in parsed_query.get("joins", []):
        for pair in join.get("agg_pairs", []):
            if pair.get("agg_func") == "COUNT":
                lt = pair["left"]["table"]
                lc = pair["left"]["column"]
                root = equiv.find(col_key(lt, lc))
                spec = specs.setdefault(root, ColumnSpec())
                if spec.column is None:
                    _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                if 1 not in spec.required and not spec.required:
                    spec.required.append(1)

    for pair in parsed_query.get("agg_joins", []):
        if pair.get("agg_func") == "COUNT":
            lt = pair["left"]["table"]
            lc = pair["left"]["column"]
            root = equiv.find(col_key(lt, lc))
            spec = specs.setdefault(root, ColumnSpec())
            if spec.column is None:
                _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
            if 1 not in spec.required and not spec.required:
                spec.required.append(1)

    # ── Sub-step 2d: Conditional aggregate branch predicates (CASE WHEN / IF / FILTER) ──
    # In relational semantics, AGG(CASE WHEN cond THEN expr ELSE NULL END) or
    # AGG(...) FILTER (WHERE cond) acts as a selection operator pushed inside the aggregate.
    # Likewise, queries combining multiple conditional aggregates over distinct branch
    # literals on the same column require rows satisfying each branch condition so that
    # no conditional aggregate evaluates over an empty partition.
    cond_multi_roots: Set[Tuple[str, str]] = set()
    if ast:
        cond_lits_by_root: Dict[Tuple[str, str], List[dict]] = {}
        null_filtered_roots: Set[Tuple[str, str]] = set()

        def _extract_lit_str(node: Optional[exp.Expression]) -> Optional[str]:
            if isinstance(node, exp.Literal):
                return node.name
            if (
                isinstance(node, exp.Neg)
                and isinstance(node.this, exp.Literal)
                and not node.this.is_string
            ):
                return "-" + str(node.this.name)
            return None

        def _extract_cond_eq_lits(
            cond_expr: Optional[exp.Expression],
            is_null_filtered: bool,
            scope_tables: List[str],
        ) -> None:
            if not cond_expr:
                return
            comp_types = (
                exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE,
                exp.Between, exp.In, exp.Like, exp.ILike,
            )
            comp_nodes = ([cond_expr] if isinstance(cond_expr, comp_types) else []) + [
                n for n in cond_expr.find_all(comp_types) if n is not cond_expr
            ]
            for comp in comp_nodes:
                arith_anc = comp.find_ancestor((exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod))
                if (
                    arith_anc is not None
                    and arith_anc.find_ancestor((exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between)) is not None
                ):
                    continue

                not_cnt = 0
                curr_p = comp.parent
                while curr_p and curr_p is not cond_expr.parent:
                    if isinstance(curr_p, exp.Not):
                        not_cnt += 1
                    curr_p = curr_p.parent
                is_neg = (not_cnt % 2 == 1) ^ bool(comp.args.get("negate"))

                if isinstance(comp, (exp.EQ, exp.Like, exp.ILike)):
                    if is_neg:
                        continue
                    l_node, r_node = comp.left, comp.right
                    l_unwrapped = l_node
                    while isinstance(l_unwrapped, (exp.Cast, exp.TryCast, exp.Paren)):
                        l_unwrapped = l_unwrapped.this
                    r_unwrapped = r_node
                    while isinstance(r_unwrapped, (exp.Cast, exp.TryCast, exp.Paren)):
                        r_unwrapped = r_unwrapped.this

                    expr_side = None
                    lit_node = None
                    if isinstance(r_unwrapped, exp.Literal) and not isinstance(l_unwrapped, exp.Literal):
                        expr_side, lit_node = l_unwrapped, r_unwrapped
                    elif isinstance(l_unwrapped, exp.Literal) and not isinstance(r_unwrapped, exp.Literal):
                        expr_side, lit_node = r_unwrapped, l_unwrapped

                    if expr_side is not None and isinstance(lit_node, exp.Literal):
                        col_node = expr_side if isinstance(expr_side, exp.Column) else None
                        extra_meta: Dict[str, Any] = {}
                        op_str = "LIKE" if isinstance(comp, (exp.Like, exp.ILike)) else "EQ"
                        lit_val = lit_node.name

                        if col_node is None and isinstance(comp, exp.EQ):
                            cols_in_expr = list(expr_side.find_all(exp.Column))
                            if len(cols_in_expr) == 1:
                                temp_meta = _extract_temporal_meta(expr_side)
                                len_meta = _extract_length_meta(expr_side)
                                sub_meta = _extract_substring_meta(expr_side)
                                if temp_meta:
                                    col_node = cols_in_expr[0]
                                    extra_meta.update(temp_meta)
                                elif len_meta:
                                    col_node = cols_in_expr[0]
                                    extra_meta.update(len_meta)
                                elif sub_meta and sub_meta[0] == 1:
                                    col_node = cols_in_expr[0]
                                    if re.match(r"^\d{4}-\d{2}$", str(lit_val).strip()):
                                        lit_val = f"{str(lit_val).strip()}-%"
                                        op_str = "LIKE"

                        if col_node is not None:
                            lit_dict = {
                                "table": col_node.table,
                                "column": col_node.name,
                                "value": lit_val,
                                "operator": op_str,
                                "scope_tables": scope_tables,
                                **extra_meta,
                            }
                            root = _resolve_literal_root(lit_dict, equiv, alias_to_table, schema)
                            cond_lits_by_root.setdefault(root, []).append(lit_dict)
                            if is_null_filtered:
                                null_filtered_roots.add(root)
                elif isinstance(comp, (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NEQ)):
                    l_unwrapped = comp.left
                    while isinstance(l_unwrapped, (exp.Cast, exp.TryCast, exp.Paren)):
                        l_unwrapped = l_unwrapped.this
                    r_unwrapped = comp.right
                    while isinstance(r_unwrapped, (exp.Cast, exp.TryCast, exp.Paren)):
                        r_unwrapped = r_unwrapped.this

                    r_lit = _extract_lit_str(r_unwrapped)
                    l_lit = _extract_lit_str(l_unwrapped)
                    expr_side = None
                    lit_val = None
                    col_on_left = True
                    if r_lit is not None and l_lit is None:
                        expr_side, lit_val, col_on_left = l_unwrapped, r_lit, True
                    elif l_lit is not None and r_lit is None:
                        expr_side, lit_val, col_on_left = r_unwrapped, l_lit, False

                    if expr_side is not None and lit_val is not None:
                        col_node = expr_side if isinstance(expr_side, exp.Column) else None
                        extra_meta = {}
                        if col_node is None:
                            cols_in_expr = list(expr_side.find_all(exp.Column))
                            if len(cols_in_expr) == 1:
                                temp_meta = _extract_temporal_meta(expr_side)
                                len_meta = _extract_length_meta(expr_side)
                                if temp_meta:
                                    col_node = cols_in_expr[0]
                                    extra_meta.update(temp_meta)
                                elif len_meta:
                                    col_node = cols_in_expr[0]
                                    extra_meta.update(len_meta)
                        if col_node is not None:
                            op_str = comp.__class__.__name__.upper()
                            if not col_on_left:
                                flip_map = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE", "NEQ": "NEQ"}
                                op_str = flip_map.get(op_str, op_str)
                            if is_neg:
                                neg_map = {"GT": "LTE", "GTE": "LT", "LT": "GTE", "LTE": "GT", "NEQ": "EQ"}
                                op_str = neg_map.get(op_str, op_str)
                            lit_dict = {
                                "table": col_node.table,
                                "column": col_node.name,
                                "value": lit_val,
                                "operator": op_str,
                                "scope_tables": scope_tables,
                                **extra_meta,
                            }
                            root = _resolve_literal_root(lit_dict, equiv, alias_to_table, schema)
                            cond_lits_by_root.setdefault(root, []).append(lit_dict)
                            if is_null_filtered:
                                null_filtered_roots.add(root)
                elif isinstance(comp, exp.Between) and not is_neg:
                    b_this = comp.this
                    while isinstance(b_this, (exp.Cast, exp.TryCast, exp.Paren)):
                        b_this = b_this.this
                    low_lit = _extract_lit_str(comp.args.get("low"))
                    high_lit = _extract_lit_str(comp.args.get("high"))
                    if isinstance(b_this, exp.Column) and low_lit is not None and high_lit is not None:
                        for b_op, b_val in (("BETWEENLOWER", low_lit), ("BETWEENUPPER", high_lit)):
                            lit_dict = {
                                "table": b_this.table,
                                "column": b_this.name,
                                "value": b_val,
                                "operator": b_op,
                                "scope_tables": scope_tables,
                            }
                            root = _resolve_literal_root(lit_dict, equiv, alias_to_table, schema)
                            cond_lits_by_root.setdefault(root, []).append(lit_dict)
                            if is_null_filtered:
                                null_filtered_roots.add(root)
                elif isinstance(comp, exp.In) and not is_neg:
                    in_this = comp.this
                    while isinstance(in_this, (exp.Cast, exp.TryCast, exp.Paren)):
                        in_this = in_this.this
                    if isinstance(in_this, exp.Column):
                        col_node = in_this
                        for item in comp.expressions or []:
                            if isinstance(item, exp.Literal):
                                lit_dict = {
                                    "table": col_node.table,
                                    "column": col_node.name,
                                    "value": item.name,
                                    "operator": "IN",
                                    "scope_tables": scope_tables,
                                }
                                root = _resolve_literal_root(lit_dict, equiv, alias_to_table, schema)
                                cond_lits_by_root.setdefault(root, []).append(lit_dict)
                                if is_null_filtered:
                                    null_filtered_roots.add(root)

        for cond_node in ast.find_all((exp.Case, exp.If, exp.Filter)):
            if cond_node.find_ancestor((exp.Where, exp.Having)) is not None:
                continue
            if isinstance(cond_node, exp.If) and isinstance(cond_node.parent, exp.Case):
                continue
            if not isinstance(cond_node, exp.Filter) and cond_node.find_ancestor(exp.AggFunc) is None:
                continue

            enclosing_sel = cond_node.find_ancestor(exp.Select)
            scope_tables = [
                t.alias or t.name
                for t in (enclosing_sel.find_all(exp.Table) if enclosing_sel else [])
                if t.find_ancestor(exp.Select) is enclosing_sel and (t.alias or t.name)
            ]
            in_sum_avg_or_div = (
                cond_node.find_ancestor((exp.Sum, exp.Avg, exp.Div, exp.Mod)) is not None
            )

            if isinstance(cond_node, exp.Case):
                default_expr = cond_node.args.get("default")
                is_zero_default = (
                    isinstance(default_expr, exp.Literal)
                    and str(default_expr.name).strip() in ("0", "0.0")
                )
                is_null_filtered = (
                    default_expr is None
                    or isinstance(default_expr, exp.Null)
                    or (is_zero_default and in_sum_avg_or_div)
                )
                case_operand = cond_node.this
                for if_branch in cond_node.args.get("ifs", []):
                    if isinstance(case_operand, exp.Column) and isinstance(if_branch.this, exp.Literal):
                        syn_eq = exp.EQ(this=case_operand.copy(), expression=if_branch.this.copy())
                        _extract_cond_eq_lits(syn_eq, is_null_filtered, scope_tables)
                    else:
                        _extract_cond_eq_lits(if_branch.this, is_null_filtered, scope_tables)
            elif isinstance(cond_node, exp.If):
                false_expr = cond_node.args.get("false")
                is_zero_false = (
                    isinstance(false_expr, exp.Literal)
                    and str(false_expr.name).strip() in ("0", "0.0")
                )
                is_null_filtered = (
                    false_expr is None
                    or isinstance(false_expr, exp.Null)
                    or (is_zero_false and in_sum_avg_or_div)
                )
                _extract_cond_eq_lits(cond_node.this, is_null_filtered, scope_tables)
            elif isinstance(cond_node, exp.Filter):
                _extract_cond_eq_lits(cond_node.expression, True, scope_tables)

        for agg_node in ast.find_all(exp.AggFunc):
            if agg_node.find_ancestor((exp.Where, exp.Having)) is not None:
                continue
            enclosing_sel = agg_node.find_ancestor(exp.Select)
            scope_tables = [
                t.alias or t.name
                for t in (enclosing_sel.find_all(exp.Table) if enclosing_sel else [])
                if t.find_ancestor(exp.Select) is enclosing_sel and (t.alias or t.name)
            ]
            parent_case = agg_node.find_ancestor(exp.Case)
            is_null_filtered = bool(
                isinstance(agg_node, (exp.Sum, exp.Avg))
                or (
                    parent_case
                    and (
                        parent_case.args.get("default") is None
                        or isinstance(parent_case.args.get("default"), exp.Null)
                        or any(isinstance(b.args.get("true"), exp.Null) for b in parent_case.args.get("ifs", []))
                    )
                )
            )
            agg_cond_anc = agg_node.find_ancestor((exp.Case, exp.If, exp.Filter))
            for comp in agg_node.find_all((exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In, exp.Like, exp.ILike)):
                if comp.find_ancestor((exp.Case, exp.If, exp.Filter)) is agg_cond_anc:
                    if comp.find_ancestor(exp.Select) is enclosing_sel:
                        _extract_cond_eq_lits(comp, is_null_filtered, scope_tables)

        for root, lit_list in cond_lits_by_root.items():
            distinct_vals = {lit["value"] for lit in lit_list if lit.get("value") != "NULL"}
            if root not in null_filtered_roots and len(distinct_vals) <= 1:
                continue
            spec = specs.setdefault(root, ColumnSpec())
            if spec.column is None:
                _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
            if spec.required or spec.lower is not None or spec.upper is not None:
                continue
            for lit in lit_list:
                _apply_literal_to_spec(spec, lit)
            if spec.lower is not None and spec.upper is not None:
                try:
                    s_low, s_up = str(spec.lower), str(spec.upper)
                    if s_low.lstrip("-").replace(".", "", 1).isdigit() and s_up.lstrip("-").replace(".", "", 1).isdigit():
                        if float(s_low) > float(s_up):
                            spec.lower = None
                            spec.upper = None
                    elif s_low > s_up:
                        spec.lower = None
                        spec.upper = None
                except Exception:
                    pass
            if len(spec.required) > 1:
                cond_multi_roots.add(root)
            elif (
                root in null_filtered_roots
                and len(distinct_vals) == 1
                and spec.table_name
                and spec.column
            ):
                for sib_alias, sib_t in alias_to_table.items():
                    if schema.find_table(sib_t) == spec.table_name:
                        sib_root = equiv.find(col_key(sib_alias, spec.column.name))
                        if sib_root != root and sib_root not in cond_lits_by_root:
                            sib_spec = specs.setdefault(sib_root, ColumnSpec())
                            if sib_spec.column is None:
                                _fill_column_metadata(sib_spec, sib_root, equiv, alias_to_table, schema)
                            if not sib_spec.required and sib_spec.lower is None and sib_spec.upper is None:
                                for lit in lit_list:
                                    _apply_literal_to_spec(sib_spec, lit)

        # ── Sub-step 2e: Self-offset column/aggregate comparisons (e.g. (min_col + 1) = col, DATE(min_col + 1)) ──
        for pat in extract_self_offset_patterns(schema, parsed_query, ast):
            t_name_pat = pat["table"]
            c_name_pat = pat["column"]
            offset_vals = compute_self_offset_values(
                schema, t_name_pat, c_name_pat, pat["offset"], pat["date_func"]
            )
            sat_pair = offset_vals["satisfying_pair"]
            for alias, t_name in alias_to_table.items():
                if t_name.upper() == t_name_pat.upper():
                    root = equiv.find(col_key(alias, c_name_pat))
                    spec = specs.setdefault(root, ColumnSpec())
                    if spec.column is None:
                        _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                    if not spec.required and spec.lower is None and spec.upper is None:
                        spec.required = list(sat_pair)
                        cond_multi_roots.add(root)

        # ── Sub-step 2e-bis: Additive sum equality comparisons (e.g. a.col + b.col = C) ──
        for sum_pat in extract_additive_sum_patterns(schema, parsed_query, ast):
            sum_vals = compute_additive_sum_values(schema, sum_pat)
            prim_pair = sum_vals["primary_pair"]
            if sum_pat["is_self_sum"]:
                t_name_pat = sum_pat["left_table"]
                c_name_pat = sum_pat["left_column"]
                for alias, t_name in alias_to_table.items():
                    if t_name.upper() == t_name_pat.upper():
                        root = equiv.find(col_key(alias, c_name_pat))
                        spec = specs.setdefault(root, ColumnSpec())
                        if spec.column is None:
                            _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                        if not spec.required and spec.lower is None and spec.upper is None:
                            spec.required = list(prim_pair)
                            cond_multi_roots.add(root)
            else:
                for (t_side, c_side), v_side in (
                    ((sum_pat["left_table"], sum_pat["left_column"]), prim_pair[0]),
                    ((sum_pat["right_table"], sum_pat["right_column"]), prim_pair[1]),
                ):
                    for alias, t_name in alias_to_table.items():
                        if t_name.upper() == t_side.upper():
                            root = equiv.find(col_key(alias, c_side))
                            spec = specs.setdefault(root, ColumnSpec())
                            if spec.column is None:
                                _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                            if not spec.required and spec.lower is None and spec.upper is None:
                                spec.required = [v_side]

        # ── Sub-step 2f: Temporal difference predicates (e.g. (JULIANDAY(ref) - JULIANDAY(col)) / 365 >= 35, STRFTIME('%Y', ref) - STRFTIME('%Y', col) >= 35) ──
        for pat in extract_temporal_diff_patterns(schema, parsed_query, ast):
            if not pat.get("from_comparison", True):
                continue
            t_name_pat = pat["table"]
            c_name_pat = pat["column"]
            ref_t_pat = pat.get("ref_table")
            ref_c_pat = pat.get("ref_column")
            diff_vals = compute_temporal_diff_values(schema, pat)
            sat_date = diff_vals["satisfying_date"]
            ref_date = pat["ref_dt"].strftime("%Y-%m-%d")

            if (
                ref_t_pat
                and ref_c_pat
                and ref_t_pat.upper() == t_name_pat.upper()
                and ref_c_pat.upper() == c_name_pat.upper()
            ):
                for alias, t_name in alias_to_table.items():
                    if t_name.upper() == t_name_pat.upper():
                        root = equiv.find(col_key(alias, c_name_pat))
                        spec = specs.setdefault(root, ColumnSpec())
                        if spec.column is None:
                            _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                        spec.is_temporal = True
                        if not spec.required and spec.lower is None and spec.upper is None:
                            spec.required = [ref_date, sat_date]
                            cond_multi_roots.add(root)
                continue

            if ref_t_pat and ref_c_pat:
                for alias, t_name in alias_to_table.items():
                    if t_name.upper() == ref_t_pat.upper():
                        ref_root = equiv.find(col_key(alias, ref_c_pat))
                        ref_spec = specs.setdefault(ref_root, ColumnSpec())
                        if ref_spec.column is None:
                            _fill_column_metadata(ref_spec, ref_root, equiv, alias_to_table, schema)
                        ref_spec.is_temporal = True
                        if not ref_spec.required and ref_spec.lower is None and ref_spec.upper is None:
                            ref_spec.required = [ref_date]

            for alias, t_name in alias_to_table.items():
                if t_name.upper() == t_name_pat.upper():
                    root = equiv.find(col_key(alias, c_name_pat))
                    spec = specs.setdefault(root, ColumnSpec())
                    if spec.column is None:
                        _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                    spec.is_temporal = True
                    if not spec.required and spec.lower is None and spec.upper is None:
                        spec.required = [sat_date]

        # ── Sub-step 2g: Scaled division / ratio comparison predicates (e.g. CAST(x AS REAL) * 100 / y < 0.18) ──
        ratio_pats_by_pair: Dict[Tuple[str, str, str, str, str], List[Dict[str, Any]]] = {}
        for r_pat in extract_ratio_comparison_patterns(schema, parsed_query, ast):
            pair_key = (
                r_pat["num_table"].upper(),
                r_pat["num_column"].upper(),
                r_pat["denom_table"].upper(),
                r_pat["denom_column"].upper(),
                r_pat["mode"],
            )
            ratio_pats_by_pair.setdefault(pair_key, []).append(r_pat)

        for pair_pats in ratio_pats_by_pair.values():
            eff_pat = dict(pair_pats[0])
            if len(pair_pats) > 1:
                lows = [p["ratio"] for p in pair_pats if p["op"] in ("GT", "GTE")]
                highs = [p["ratio"] for p in pair_pats if p["op"] in ("LT", "LTE")]
                if lows and highs and max(lows) < min(highs):
                    eff_pat["ratio"] = (max(lows) + min(highs)) / 2
                    eff_pat["op"] = "BETWEEN"

            ratio_vals = compute_ratio_comparison_values(schema, eff_pat)
            num_val = ratio_vals["num_val"]
            denom_val = ratio_vals["denom_val"]

            num_roots = [
                equiv.find(col_key(alias, eff_pat["num_column"]))
                for alias, t_name in alias_to_table.items()
                if t_name.upper() == eff_pat["num_table"].upper()
            ]
            denom_roots = [
                equiv.find(col_key(alias, eff_pat["denom_column"]))
                for alias, t_name in alias_to_table.items()
                if t_name.upper() == eff_pat["denom_table"].upper()
            ]
            for n_root in set(num_roots):
                n_spec = specs.setdefault(n_root, ColumnSpec())
                if n_spec.column is None:
                    _fill_column_metadata(n_spec, n_root, equiv, alias_to_table, schema)
                if not n_spec.required:
                    n_ok = True
                    try:
                        if n_spec.lower is not None and float(num_val) <= float(n_spec.lower):
                            n_ok = False
                        if n_spec.upper is not None and float(num_val) >= float(n_spec.upper):
                            n_ok = False
                    except (ValueError, TypeError):
                        pass
                    if n_ok:
                        n_spec.required = [num_val]
                        n_spec.lower = None
                        n_spec.upper = None

            for d_root in set(denom_roots):
                d_spec = specs.setdefault(d_root, ColumnSpec())
                if d_spec.column is None:
                    _fill_column_metadata(d_spec, d_root, equiv, alias_to_table, schema)
                if not d_spec.required:
                    d_ok = True
                    try:
                        if d_spec.lower is not None and float(denom_val) <= float(d_spec.lower):
                            d_ok = False
                        if d_spec.upper is not None and float(denom_val) >= float(d_spec.upper):
                            d_ok = False
                    except (ValueError, TypeError):
                        pass
                    if d_ok:
                        d_spec.required = [denom_val]
                        d_spec.lower = None
                        d_spec.upper = None

    # ── Sub-step 2b: Complex predicates (arithmetic expressions) via Z3 ──
    # If the WHERE/HAVING/JOIN-ON contains arithmetic or literal value constraints
    # (e.g. a.x + b.y > 10), invoke the Z3 solver to find satisfying assignments.
    _value_or_arith_types = (exp.Literal, exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg)
    where_ast = parsed_query.get("where_ast")
    having_ast = parsed_query.get("having_ast")
    has_complex_expr = (
        bool(where_ast and list(where_ast.find_all(_value_or_arith_types))) or
        bool(having_ast and list(having_ast.find_all(_value_or_arith_types))) or
        any(
            join_node.args.get("on")
            and bool(list(join_node.args.get("on").find_all((exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NEQ))))
            and bool(list(join_node.args.get("on").find_all(_value_or_arith_types)))
            for join_node in (parsed_query.get("ast").find_all(exp.Join) if parsed_query.get("ast") else [])
        )
    )
    # ── Sub-step 4a: Compute initial min_row_count from Z3 solution ──
    min_row_count = 1
    z3_row_count = 1
    pre_z3_uppers: Dict[Tuple[str, str], Any] = {
        r: s.upper for r, s in specs.items() if s.upper is not None
    }
    pre_z3_lowers: Dict[Tuple[str, str], Any] = {
        r: s.lower for r, s in specs.items() if s.lower is not None
    }
    if has_complex_expr:
        try:
            z3_solution = solve_query_constraints(schema, parsed_query, alias_to_table)
            if z3_solution:
                has_row_count = "ROW_COUNT" in z3_solution
                if has_row_count and isinstance(z3_solution["ROW_COUNT"], int):
                    z3_row_count = max(z3_row_count, z3_solution["ROW_COUNT"])
                arith_col_names: Set[str] = (
                    {
                        c.name.upper()
                        for ar in ast.find_all((exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod))
                        for c in ar.find_all(exp.Column)
                        if c.name
                    }
                    if ast
                    else set()
                )
                agg_num_col_names: Set[str] = (
                    {
                        c.name.upper()
                        for ag in ast.find_all((exp.Avg, exp.Sum, exp.Ln, exp.Exp))
                        for c in ag.find_all(exp.Column)
                        if c.name
                    }
                    if ast
                    else set()
                )
                for key, val in z3_solution.items():
                    if key == "ROW_COUNT" or not isinstance(key, tuple) or len(key) != 2:
                        continue
                    alias, col_name = key
                    root = equiv.find(col_key(alias, col_name))
                    spec = specs.setdefault(root, ColumnSpec())
                    if spec.column is None:
                        _fill_column_metadata(spec, root, equiv, alias_to_table, schema)
                    if val is not None and val not in spec.required:
                        bounds_ok = val not in spec.disallowed
                        if bounds_ok and not has_row_count and spec.is_valid_range():
                            if spec.lower is not None:
                                try:
                                    if float(val) < float(spec.lower):
                                        bounds_ok = False
                                except (ValueError, TypeError):
                                    if str(val) < str(spec.lower):
                                        bounds_ok = False
                            if bounds_ok and spec.upper is not None:
                                try:
                                    if float(val) > float(spec.upper):
                                        bounds_ok = False
                                except (ValueError, TypeError):
                                    if str(val) > str(spec.upper):
                                        bounds_ok = False
                        is_pure_range_non_arith = (
                            not has_row_count
                            and not spec.required
                            and (spec.lower is not None or spec.upper is not None)
                            and spec.is_valid_range()
                            and (col_name.upper() in agg_num_col_names or root[1].upper() in agg_num_col_names)
                            and col_name.upper() not in arith_col_names
                            and root[1].upper() not in arith_col_names
                        )
                        # Add solved value if no explicit requirement exists yet or for arithmetic columns
                        if bounds_ok and not is_pure_range_non_arith and (not spec.required or spec.lower is not None or spec.upper is not None):
                            spec.required.append(val)
                            if has_row_count:
                                spec.lower = None
                                spec.upper = None
        except Exception as e:
            logger.debug(f"Z3 solving in build_column_specs skipped: {e}")

    # ── Mark specs that originate from subquery predicates ──
    # (influences padding strategy: subquery columns get distinct values)
    _mark_subquery_specs(specs, parsed_query, equiv, alias_to_table, schema)

    # ── Sub-step 3: Query structure flags ──
    # GROUP BY columns → is_group_key (repeat values to form groups)
    # COUNT(DISTINCT col) columns → must_be_unique (all values distinct)
    _collect_group_by_roots(specs, parsed_query, equiv, alias_to_table)
    _collect_distinct_count_roots(specs, parsed_query, equiv, alias_to_table, schema)

    # ── Sub-step 4b: Refine min_row_count from HAVING, LIMIT/OFFSET, window offsets, subqueries ──
    # HAVING COUNT(*)>=N requires at least N rows; LIMIT M OFFSET K requires
    # K+M+3 rows; LEAD/LAG(k) requires k+1 rows; subquery inequalities need ≥3 rows.
    having_min, forbidden_counts = _extract_count_bounds(parsed_query)
    min_row_count = max(min_row_count, having_min)
    min_row_count = max(
        min_row_count,
        _extract_limit_offset_row_count(parsed_query, include_limit_padding=include_limit_padding),
    )
    min_row_count = max(min_row_count, _extract_window_offset_row_count(parsed_query))
    if _has_subquery_inequality(parsed_query):
        min_row_count = max(min_row_count, 3)
    if having_min >= 2 and any(s.is_asymmetric_group_key for s in specs.values()):
        min_row_count = max(min_row_count, 2 * having_min + 1)
    if min_row_count in forbidden_counts:
        if min_row_count > 1 and (min_row_count - 1) >= having_min and (min_row_count - 1) not in forbidden_counts:
            min_row_count -= 1
        else:
            while min_row_count in forbidden_counts:
                min_row_count += 1

    # ── Sub-step 4c: Unfiltered FK anti-join NULL constraints & scaled aggregate comparisons ──
    if ast:
        numeric_anon_names = {
            "abs", "round", "ceil", "ceiling", "floor", "sqrt", "ln", "log",
            "log10", "log2", "exp", "power", "pow", "sign",
        }
        numeric_math_types = (
            exp.Sum, exp.Avg, exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg,
            exp.Abs, exp.Round, exp.Ceil, exp.Floor, exp.Sqrt, exp.Ln, exp.Log, exp.Exp, exp.Pow,
        )

        def _extract_direct_numeric_cols(expr_node: Optional[exp.Expression]) -> List[exp.Column]:
            if expr_node is None:
                return []
            if isinstance(expr_node, exp.Column):
                return [expr_node]
            if isinstance(expr_node, (exp.Paren, exp.Distinct, exp.Cast, exp.TryCast, exp.Neg)):
                if isinstance(expr_node, exp.Distinct) and expr_node.expressions:
                    out: List[exp.Column] = []
                    for sub_e in expr_node.expressions:
                        out.extend(_extract_direct_numeric_cols(sub_e))
                    return out
                return _extract_direct_numeric_cols(expr_node.this)
            if isinstance(expr_node, (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod)):
                return _extract_direct_numeric_cols(expr_node.left) + _extract_direct_numeric_cols(expr_node.right)
            if isinstance(expr_node, (exp.Sum, exp.Avg, exp.Abs, exp.Round, exp.Ceil, exp.Floor, exp.Sqrt, exp.Ln, exp.Log, exp.Exp, exp.Pow)):
                return _extract_direct_numeric_cols(expr_node.this)
            if isinstance(expr_node, exp.Anonymous) and (expr_node.name or "").lower() in numeric_anon_names:
                return _extract_direct_numeric_cols(expr_node.expressions[0]) if expr_node.expressions else []
            if isinstance(expr_node, (exp.Coalesce, exp.Nullif)):
                out = _extract_direct_numeric_cols(expr_node.this)
                for sub_e in expr_node.expressions or []:
                    out.extend(_extract_direct_numeric_cols(sub_e))
                return out
            if isinstance(expr_node, exp.Case):
                out = []
                for if_b in expr_node.args.get("ifs") or []:
                    out.extend(_extract_direct_numeric_cols(if_b.args.get("true")))
                out.extend(_extract_direct_numeric_cols(expr_node.args.get("default")))
                return out
            if isinstance(expr_node, exp.If):
                return _extract_direct_numeric_cols(expr_node.args.get("true")) + _extract_direct_numeric_cols(expr_node.args.get("false"))
            return []

        numeric_col_nodes: List[exp.Column] = []
        for num_node in ast.find_all(numeric_math_types):
            numeric_col_nodes.extend(_extract_direct_numeric_cols(num_node))
        for anon_node in ast.find_all(exp.Anonymous):
            if (anon_node.name or "").lower() in numeric_anon_names:
                numeric_col_nodes.extend(_extract_direct_numeric_cols(anon_node))
        for cast_node in ast.find_all((exp.Cast, exp.TryCast)):
            to_type = (cast_node.to.sql().lower() if cast_node.to else "")
            if any(k in to_type for k in ("int", "real", "floa", "doub", "num", "dec")):
                numeric_col_nodes.extend(_extract_direct_numeric_cols(cast_node.this))

        alias_expr_cols: Dict[str, List[exp.Column]] = {}
        for sel_node in ast.find_all(exp.Select):
            for expr in sel_node.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias and not expr.find(exp.Count):
                    a_up = expr.alias.upper()
                    for inner_c in expr.this.find_all(exp.Column):
                        if not inner_c.name or inner_c.find_ancestor(exp.Count) is not None:
                            continue
                        win_anc = inner_c.find_ancestor(exp.Window)
                        if win_anc is not None and (
                            win_anc.this is None
                            or inner_c not in list(win_anc.this.find_all(exp.Column))
                        ):
                            continue
                        alias_expr_cols.setdefault(a_up, []).append(inner_c)

        expanded_numeric_cols: List[exp.Column] = list(numeric_col_nodes)
        visited_num_aliases: Set[str] = set()
        idx_nc = 0
        while idx_nc < len(expanded_numeric_cols):
            cur_c = expanded_numeric_cols[idx_nc]
            idx_nc += 1
            c_up = (cur_c.name or "").upper()
            if c_up and c_up in alias_expr_cols and c_up not in visited_num_aliases:
                visited_num_aliases.add(c_up)
                expanded_numeric_cols.extend(alias_expr_cols[c_up])

        for c_node in expanded_numeric_cols:
            c_alias = _resolve_col_alias_in_scope(c_node)
            if c_alias and c_alias in alias_to_table:
                c_root = equiv.find(col_key(c_alias, c_node.name))
                c_spec = specs.setdefault(c_root, ColumnSpec())
                if c_spec.column is None:
                    _fill_column_metadata(c_spec, c_root, equiv, alias_to_table, schema)
                if c_spec.column and c_spec.column.is_text and not c_spec.is_temporal:
                    c_spec.is_numeric_text = True

        antijoin_null_cols, _ = find_unfiltered_fk_antijoin_null_cols(
            schema, ast, list(alias_to_table.items())
        )
        for a_null, c_null in antijoin_null_cols:
            root_null = equiv.find(col_key(a_null, c_null))
            spec_null = specs.setdefault(root_null, ColumnSpec())
            if spec_null.column is None:
                _fill_column_metadata(spec_null, root_null, equiv, alias_to_table, schema)
            if None not in spec_null.required:
                spec_null.required.append(None)

        def _extract_num_lit(node: Optional[exp.Expression]) -> Optional[float]:
            curr = node
            while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
                curr = curr.this
            if isinstance(curr, exp.Literal) and not curr.is_string:
                try:
                    return float(curr.this)
                except (ValueError, TypeError):
                    return None
            if (
                isinstance(curr, exp.Neg)
                and isinstance(curr.this, exp.Literal)
                and not curr.this.is_string
            ):
                try:
                    return -float(curr.this.this)
                except (ValueError, TypeError):
                    return None
            return None

        def _parse_scaled_agg_expr(
            node: Optional[exp.Expression], default_scope_sel: Optional[exp.Select] = None
        ) -> Optional[Tuple[exp.AggFunc, exp.Column, Optional[exp.Select], float, float]]:
            curr = node
            while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
                curr = curr.this
            if curr is None:
                return None
            if isinstance(curr, exp.Subquery):
                sub_sel = curr.this if isinstance(curr.this, exp.Select) else curr.find(exp.Select)
                if sub_sel and len(sub_sel.expressions or []) == 1:
                    inner_expr = sub_sel.expressions[0]
                    if isinstance(inner_expr, exp.Alias):
                        inner_expr = inner_expr.this
                    return _parse_scaled_agg_expr(inner_expr, sub_sel)
                return None
            if isinstance(curr, exp.Add):
                c_l, c_r = _extract_num_lit(curr.left), _extract_num_lit(curr.right)
                if c_l is not None:
                    res = _parse_scaled_agg_expr(curr.right, default_scope_sel)
                    return (res[0], res[1], res[2], res[3], res[4] + c_l) if res else None
                if c_r is not None:
                    res = _parse_scaled_agg_expr(curr.left, default_scope_sel)
                    return (res[0], res[1], res[2], res[3], res[4] + c_r) if res else None
            if isinstance(curr, exp.Sub):
                c_r = _extract_num_lit(curr.right)
                if c_r is not None:
                    res = _parse_scaled_agg_expr(curr.left, default_scope_sel)
                    return (res[0], res[1], res[2], res[3], res[4] - c_r) if res else None
            if isinstance(curr, exp.Mul):
                c_l, c_r = _extract_num_lit(curr.left), _extract_num_lit(curr.right)
                if c_l is not None and c_l > 0:
                    res = _parse_scaled_agg_expr(curr.right, default_scope_sel)
                    return (res[0], res[1], res[2], res[3] * c_l, res[4] * c_l) if res else None
                if c_r is not None and c_r > 0:
                    res = _parse_scaled_agg_expr(curr.left, default_scope_sel)
                    return (res[0], res[1], res[2], res[3] * c_r, res[4] * c_r) if res else None
            if isinstance(curr, exp.Div):
                c_r = _extract_num_lit(curr.right)
                if c_r is not None and c_r > 0:
                    res = _parse_scaled_agg_expr(curr.left, default_scope_sel)
                    return (res[0], res[1], res[2], res[3] / c_r, res[4] / c_r) if res else None
            if isinstance(curr, (exp.Sum, exp.Avg, exp.Min, exp.Max)):
                arg = curr.this
                while isinstance(arg, (exp.Distinct, exp.Paren, exp.Cast, exp.TryCast)):
                    arg = arg.expressions[0] if isinstance(arg, exp.Distinct) and arg.expressions else arg.this
                scope_sel = default_scope_sel or curr.find_ancestor(exp.Select)
                if isinstance(arg, exp.Column):
                    return (curr, arg, scope_sel, 1.0, 0.0)
                if isinstance(arg, exp.Mul):
                    c_l, c_r = _extract_num_lit(arg.left), _extract_num_lit(arg.right)
                    if c_l is not None and c_l > 0 and isinstance(arg.right, exp.Column):
                        return (curr, arg.right, scope_sel, c_l, 0.0)
                    if c_r is not None and c_r > 0 and isinstance(arg.left, exp.Column):
                        return (curr, arg.left, scope_sel, c_r, 0.0)
            is_exp_fn = isinstance(curr, exp.Exp) or (
                isinstance(curr, exp.Anonymous) and (curr.name or "").lower() == "exp"
            )
            if is_exp_fn:
                exp_arg = (
                    curr.this
                    if isinstance(curr, exp.Exp)
                    else (curr.expressions[0] if getattr(curr, "expressions", None) else None)
                )
                while isinstance(exp_arg, (exp.Paren, exp.Cast, exp.TryCast)):
                    exp_arg = exp_arg.this
                if isinstance(exp_arg, exp.Avg):
                    avg_arg = exp_arg.this
                    while isinstance(avg_arg, (exp.Distinct, exp.Paren, exp.Cast, exp.TryCast)):
                        avg_arg = avg_arg.expressions[0] if isinstance(avg_arg, exp.Distinct) and avg_arg.expressions else avg_arg.this
                    is_ln_fn = isinstance(avg_arg, (exp.Ln, exp.Log)) or (
                        isinstance(avg_arg, exp.Anonymous) and (avg_arg.name or "").lower() in ("ln", "log")
                    )
                    if is_ln_fn:
                        ln_arg = (
                            avg_arg.this
                            if isinstance(avg_arg, (exp.Ln, exp.Log))
                            else (avg_arg.expressions[0] if getattr(avg_arg, "expressions", None) else None)
                        )
                        while isinstance(ln_arg, (exp.Paren, exp.Cast, exp.TryCast)):
                            ln_arg = ln_arg.this
                        if isinstance(ln_arg, exp.Column):
                            scope_sel = default_scope_sel or exp_arg.find_ancestor(exp.Select)
                            return (exp_arg, ln_arg, scope_sel, 1.0, 0.0)
            return None

        def _extract_col_diff_expr(
            node: Optional[exp.Expression], default_scope_sel: Optional[exp.Select] = None
        ) -> Optional[Tuple[exp.Column, exp.Column, Optional[exp.Select], float]]:
            curr = node
            while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast, exp.Distinct)):
                curr = curr.expressions[0] if isinstance(curr, exp.Distinct) and curr.expressions else curr.this
            if curr is None:
                return None
            if isinstance(curr, (exp.Sum, exp.Avg, exp.Min, exp.Max)):
                return _extract_col_diff_expr(curr.this, default_scope_sel or curr.find_ancestor(exp.Select))
            if isinstance(curr, exp.Add):
                c_l, c_r = _extract_num_lit(curr.left), _extract_num_lit(curr.right)
                if c_l is not None:
                    res = _extract_col_diff_expr(curr.right, default_scope_sel)
                    return (res[0], res[1], res[2], res[3] + c_l) if res else None
                if c_r is not None:
                    res = _extract_col_diff_expr(curr.left, default_scope_sel)
                    return (res[0], res[1], res[2], res[3] + c_r) if res else None
            if isinstance(curr, exp.Sub):
                c_r = _extract_num_lit(curr.right)
                if c_r is not None:
                    res = _extract_col_diff_expr(curr.left, default_scope_sel)
                    return (res[0], res[1], res[2], res[3] - c_r) if res else None
                l_col, r_col = curr.left, curr.right
                while isinstance(l_col, (exp.Paren, exp.Cast, exp.TryCast)):
                    l_col = l_col.this
                while isinstance(r_col, (exp.Paren, exp.Cast, exp.TryCast)):
                    r_col = r_col.this
                if isinstance(l_col, exp.Column) and isinstance(r_col, exp.Column):
                    return (l_col, r_col, default_scope_sel or curr.find_ancestor(exp.Select), 0.0)
            return None

        agg_alias_map: Dict[Tuple[str, str], Tuple[exp.AggFunc, Tuple[str, str], float, float]] = {}
        diff_alias_map: Dict[Tuple[str, str], Tuple[Tuple[str, str], Tuple[str, str], float]] = {}
        win_or_col_alias_map: Dict[Tuple[str, str], Tuple[str, str]] = {}
        for sel in ast.find_all(exp.Select):
            parent_sq = sel.parent if isinstance(sel.parent, (exp.Subquery, exp.CTE)) else None
            sq_alias = (parent_sq.alias or "").upper() if parent_sq else ""
            sq_aliases = [sq_alias] if sq_alias else []
            if isinstance(parent_sq, exp.CTE) and sq_alias:
                for t_ref in ast.find_all(exp.Table):
                    if (t_ref.name or "").upper() == sq_alias and t_ref.alias:
                        t_a_up = t_ref.alias.upper()
                        if t_a_up not in sq_aliases:
                            sq_aliases.append(t_a_up)
            for expr in sel.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias:
                    parsed_diff = _extract_col_diff_expr(expr.this, sel)
                    if parsed_diff is not None:
                        p_col, n_col, _, d_off = parsed_diff
                        p_alias = _resolve_col_alias_in_scope(p_col)
                        n_alias = _resolve_col_alias_in_scope(n_col)
                        if p_alias and p_alias in alias_to_table and n_alias and n_alias in alias_to_table:
                            p_root = equiv.find(col_key(p_alias, p_col.name))
                            n_root = equiv.find(col_key(n_alias, n_col.name))
                            if p_root != n_root:
                                d_info = (p_root, n_root, d_off)
                                for sa in sq_aliases:
                                    diff_alias_map[(sa, expr.alias.upper())] = d_info
                                diff_alias_map.setdefault(("", expr.alias.upper()), d_info)
                    parsed_agg = _parse_scaled_agg_expr(expr.this, sel)
                    if parsed_agg is not None:
                        agg_node, inner_col, _, scale, offset = parsed_agg
                        inner_alias = _resolve_col_alias_in_scope(inner_col)
                        if inner_alias and inner_alias in alias_to_table:
                            inner_root = equiv.find(col_key(inner_alias, inner_col.name))
                            info = (agg_node, inner_root, scale, offset)
                            for sa in sq_aliases:
                                agg_alias_map[(sa, expr.alias.upper())] = info
                            agg_alias_map.setdefault(("", expr.alias.upper()), info)
                    else:
                        unwrapped_e = expr.this
                        while isinstance(unwrapped_e, (exp.Paren, exp.Cast, exp.TryCast)):
                            unwrapped_e = unwrapped_e.this
                        target_col: Optional[exp.Column] = None
                        if isinstance(unwrapped_e, exp.Column):
                            target_col = unwrapped_e
                        elif isinstance(unwrapped_e, exp.Window) and isinstance(
                            unwrapped_e.this, (exp.Sum, exp.Avg, exp.Min, exp.Max, exp.FirstValue, exp.LastValue)
                        ):
                            win_arg = unwrapped_e.this.this
                            while isinstance(win_arg, (exp.Distinct, exp.Paren, exp.Cast, exp.TryCast)):
                                win_arg = win_arg.expressions[0] if isinstance(win_arg, exp.Distinct) and win_arg.expressions else win_arg.this
                            if isinstance(win_arg, exp.Column):
                                target_col = win_arg
                        if target_col is not None:
                            inner_alias = _resolve_col_alias_in_scope(target_col)
                            if inner_alias and inner_alias in alias_to_table:
                                col_info = (inner_alias, target_col.name)
                                for sa in sq_aliases:
                                    win_or_col_alias_map[(sa, expr.alias.upper())] = col_info
                                win_or_col_alias_map.setdefault(("", expr.alias.upper()), col_info)

        def _resolve_agg_side(
            side_node: Optional[exp.Expression],
            default_scope_sel: Optional[exp.Select] = None,
        ) -> Optional[Tuple[exp.AggFunc, Tuple[str, str], float, float]]:
            curr = side_node
            while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
                curr = curr.this
            if curr is None:
                return None
            if isinstance(curr, exp.Subquery):
                sub_sel = curr.this if isinstance(curr.this, exp.Select) else curr.find(exp.Select)
                if sub_sel and len(sub_sel.expressions or []) == 1:
                    inner_expr = sub_sel.expressions[0]
                    if isinstance(inner_expr, exp.Alias):
                        inner_expr = inner_expr.this
                    return _resolve_agg_side(inner_expr, sub_sel)
                return None
            if isinstance(curr, exp.Column):
                key = ((curr.table or "").upper(), (curr.name or "").upper())
                if key in agg_alias_map:
                    return agg_alias_map[key]
                if not key[0]:
                    enc_sel = default_scope_sel or curr.find_ancestor(exp.Select)
                    if enc_sel:
                        for src_node in enc_sel.find_all((exp.Table, exp.Subquery)):
                            if src_node.find_ancestor(exp.Select) is enc_sel:
                                src_a = (src_node.alias or src_node.name or "").upper()
                                if src_a and (src_a, key[1]) in agg_alias_map:
                                    return agg_alias_map[(src_a, key[1])]
                    return agg_alias_map.get(("", key[1]))
                return None
            if isinstance(curr, exp.Mul):
                c_l, c_r = _extract_num_lit(curr.left), _extract_num_lit(curr.right)
                if c_l is not None and c_l > 0 and isinstance(curr.right, exp.Column):
                    base_info = _resolve_agg_side(curr.right, default_scope_sel)
                    if base_info:
                        return (base_info[0], base_info[1], base_info[2] * c_l, base_info[3] * c_l)
                if c_r is not None and c_r > 0 and isinstance(curr.left, exp.Column):
                    base_info = _resolve_agg_side(curr.left, default_scope_sel)
                    if base_info:
                        return (base_info[0], base_info[1], base_info[2] * c_r, base_info[3] * c_r)
            parsed_direct = _parse_scaled_agg_expr(curr, default_scope_sel)
            if parsed_direct is not None:
                agg_node, inner_col, scope_sel, scale, offset = parsed_direct
                col_t_up = (inner_col.table or "").upper()
                col_n_up = (inner_col.name or "").upper()
                if col_t_up and (col_t_up, col_n_up) in agg_alias_map:
                    _, b_root, b_scale, b_off = agg_alias_map[(col_t_up, col_n_up)]
                    return (agg_node, b_root, scale * b_scale, scale * b_off + offset)
                if not col_t_up and scope_sel is not None:
                    for src_node in scope_sel.find_all((exp.Subquery, exp.Table)):
                        if src_node.find_ancestor(exp.Select) is scope_sel:
                            src_a = (src_node.alias or src_node.name or "").upper()
                            if src_a and (src_a, col_n_up) in agg_alias_map:
                                _, b_root, b_scale, b_off = agg_alias_map[(src_a, col_n_up)]
                                return (agg_node, b_root, scale * b_scale, scale * b_off + offset)
                inner_alias = _resolve_col_alias_in_scope(inner_col)
                if inner_alias and inner_alias in alias_to_table:
                    return (agg_node, equiv.find(col_key(inner_alias, inner_col.name)), scale, offset)
            return None

        def _resolve_diff_side(
            side_node: Optional[exp.Expression],
        ) -> Optional[Tuple[Tuple[str, str], Tuple[str, str], float]]:
            curr = side_node
            while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
                curr = curr.this
            if curr is None:
                return None
            if isinstance(curr, exp.Column):
                key = ((curr.table or "").upper(), (curr.name or "").upper())
                if key in diff_alias_map:
                    return diff_alias_map[key]
                if not key[0]:
                    return diff_alias_map.get(("", key[1]))
                return None
            parsed_d = _extract_col_diff_expr(curr)
            if parsed_d is not None:
                p_col, n_col, _, d_off = parsed_d
                p_alias = _resolve_col_alias_in_scope(p_col)
                n_alias = _resolve_col_alias_in_scope(n_col)
                if p_alias and p_alias in alias_to_table and n_alias and n_alias in alias_to_table:
                    p_root = equiv.find(col_key(p_alias, p_col.name))
                    n_root = equiv.find(col_key(n_alias, n_col.name))
                    if p_root != n_root:
                        return (p_root, n_root, d_off)
            return None

        def _get_same_table_col_roots(base_root: Tuple[str, str]) -> List[Tuple[str, str]]:
            b_spec = specs.get(base_root)
            t_key = b_spec.table_name if b_spec else None
            c_name = b_spec.column.name if (b_spec and b_spec.column) else base_root[1]
            if not t_key:
                for a_k, tn_k in alias_to_table.items():
                    if a_k.upper() == base_root[0] or tn_k.upper() == base_root[0]:
                        t_key = schema.find_table(tn_k)
                        break
            if not t_key or not c_name:
                return [base_root]
            out_roots: List[Tuple[str, str]] = [base_root]
            for a_k, tn_k in alias_to_table.items():
                if schema.find_table(tn_k) == t_key:
                    r_k = equiv.find(col_key(a_k, c_name))
                    if r_k not in out_roots:
                        out_roots.append(r_k)
            return out_roots

        for r_up, u_prev in pre_z3_uppers.items():
            s_up = specs.get(r_up)
            if s_up is not None and s_up.upper is None:
                s_up.upper = u_prev
                if r_up in pre_z3_lowers and s_up.lower is None:
                    try:
                        if float(pre_z3_lowers[r_up]) <= float(u_prev):
                            s_up.lower = pre_z3_lowers[r_up]
                    except (ValueError, TypeError):
                        pass
        for s_chk in specs.values():
            _apply_single_column_numeric_check_bounds(s_chk)

        sum_expr_alias_map: Dict[Tuple[str, str], Tuple[List[Tuple[str, str]], float]] = {}

        def _extract_sum_expr_info(
            node: Optional[exp.Expression], default_scope_sel: Optional[exp.Select] = None
        ) -> Optional[Tuple[List[Tuple[str, str]], float]]:
            curr = node
            while isinstance(curr, (exp.Paren, exp.Cast, exp.TryCast)):
                curr = curr.this
            if curr is None:
                return None
            if isinstance(curr, exp.Subquery):
                sub_sel = curr.this if isinstance(curr.this, exp.Select) else curr.find(exp.Select)
                if sub_sel and len(sub_sel.expressions or []) == 1:
                    inner_expr = sub_sel.expressions[0]
                    if isinstance(inner_expr, exp.Alias):
                        inner_expr = inner_expr.this
                    return _extract_sum_expr_info(inner_expr, sub_sel)
                return None
            if isinstance(curr, exp.Window):
                if isinstance(curr.this, exp.Sum):
                    return _extract_sum_expr_info(
                        curr.this, default_scope_sel or curr.find_ancestor(exp.Select)
                    )
                return None
            if isinstance(curr, exp.Sum):
                arg = curr.this
                while isinstance(arg, (exp.Distinct, exp.Paren, exp.Cast, exp.TryCast)):
                    arg = arg.expressions[0] if isinstance(arg, exp.Distinct) and arg.expressions else arg.this
                scope_sel = default_scope_sel or curr.find_ancestor(exp.Select)
                if isinstance(arg, exp.Column):
                    col_t_up = (arg.table or "").upper()
                    col_n_up = (arg.name or "").upper()
                    if col_t_up and (col_t_up, col_n_up) in sum_expr_alias_map:
                        return sum_expr_alias_map[(col_t_up, col_n_up)]
                    if not col_t_up and scope_sel is not None:
                        for src_node in scope_sel.find_all((exp.Subquery, exp.Table)):
                            if src_node.find_ancestor(exp.Select) is scope_sel:
                                src_a = (src_node.alias or src_node.name or "").upper()
                                if src_a and (src_a, col_n_up) in sum_expr_alias_map:
                                    return sum_expr_alias_map[(src_a, col_n_up)]
                    c_alias = _resolve_col_alias_in_scope(arg)
                    if c_alias and c_alias in alias_to_table:
                        return ([equiv.find(col_key(c_alias, arg.name))], 1.0)
                elif isinstance(arg, exp.Mul):
                    l_arg, r_arg = arg.left, arg.right
                    while isinstance(l_arg, (exp.Paren, exp.Cast, exp.TryCast)):
                        l_arg = l_arg.this
                    while isinstance(r_arg, (exp.Paren, exp.Cast, exp.TryCast)):
                        r_arg = r_arg.this
                    if isinstance(l_arg, exp.Column) and isinstance(r_arg, exp.Column):
                        a_l = _resolve_col_alias_in_scope(l_arg)
                        a_r = _resolve_col_alias_in_scope(r_arg)
                        if a_l and a_l in alias_to_table and a_r and a_r in alias_to_table:
                            return (
                                [
                                    equiv.find(col_key(a_l, l_arg.name)),
                                    equiv.find(col_key(a_r, r_arg.name)),
                                ],
                                1.0,
                            )
                    c_l, c_r = _extract_num_lit(l_arg), _extract_num_lit(r_arg)
                    if c_l is not None and c_l > 0 and isinstance(r_arg, exp.Column):
                        a_r = _resolve_col_alias_in_scope(r_arg)
                        if a_r and a_r in alias_to_table:
                            return ([equiv.find(col_key(a_r, r_arg.name))], float(c_l))
                    if c_r is not None and c_r > 0 and isinstance(l_arg, exp.Column):
                        a_l = _resolve_col_alias_in_scope(l_arg)
                        if a_l and a_l in alias_to_table:
                            return ([equiv.find(col_key(a_l, l_arg.name))], float(c_r))
                return None
            if isinstance(curr, exp.Column):
                key = ((curr.table or "").upper(), (curr.name or "").upper())
                if key in sum_expr_alias_map:
                    return sum_expr_alias_map[key]
                if not key[0]:
                    enc_sel = default_scope_sel or curr.find_ancestor(exp.Select)
                    if enc_sel:
                        for src_node in enc_sel.find_all((exp.Table, exp.Subquery)):
                            if src_node.find_ancestor(exp.Select) is enc_sel:
                                src_a = (src_node.alias or src_node.name or "").upper()
                                if src_a and (src_a, key[1]) in sum_expr_alias_map:
                                    return sum_expr_alias_map[(src_a, key[1])]
                    return sum_expr_alias_map.get(("", key[1]))
            return None

        for sel in ast.find_all(exp.Select):
            parent_sq = sel.parent if isinstance(sel.parent, (exp.Subquery, exp.CTE)) else None
            sq_alias = (parent_sq.alias or "").upper() if parent_sq else ""
            sq_aliases = [sq_alias] if sq_alias else []
            if isinstance(parent_sq, exp.CTE) and sq_alias:
                for t_ref in ast.find_all(exp.Table):
                    if (t_ref.name or "").upper() == sq_alias and t_ref.alias:
                        t_a_up = t_ref.alias.upper()
                        if t_a_up not in sq_aliases:
                            sq_aliases.append(t_a_up)
            for expr in sel.expressions or []:
                if isinstance(expr, exp.Alias) and expr.alias:
                    sum_info = _extract_sum_expr_info(expr.this, sel)
                    if sum_info is not None:
                        for sa in sq_aliases:
                            sum_expr_alias_map[(sa, expr.alias.upper())] = sum_info
                        sum_expr_alias_map.setdefault(("", expr.alias.upper()), sum_info)

        # Pass 1: Propagate MAX(col) <= U / < U (including scalar subqueries and CTE MAX aliases) into spec.upper
        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
            if comp.find_ancestor((exp.Where, exp.Having)) is None:
                continue
            curr_p = comp
            is_neg_exists = False
            not_cnt = 0
            while curr_p.parent:
                if isinstance(curr_p.parent, exp.Not):
                    not_cnt += 1
                if (
                    isinstance(curr_p.parent, exp.Exists)
                    and curr_p.parent.parent
                    and isinstance(curr_p.parent.parent, exp.Not)
                ):
                    is_neg_exists = True
                    break
                curr_p = curr_p.parent
            if is_neg_exists:
                continue
            is_neg = (not_cnt % 2 == 1) ^ bool(comp.args.get("negate"))

            l_agg = _resolve_agg_side(comp.left)
            r_agg = _resolve_agg_side(comp.right)
            l_lit = _extract_num_lit(comp.left)
            r_lit = _extract_num_lit(comp.right)

            max_info = None
            lit_bound = None
            max_on_left = True
            if l_agg is not None and isinstance(l_agg[0], exp.Max) and r_lit is not None:
                max_info, lit_bound, max_on_left = l_agg, r_lit, True
            elif r_agg is not None and isinstance(r_agg[0], exp.Max) and l_lit is not None:
                max_info, lit_bound, max_on_left = r_agg, l_lit, False
            if max_info is None or lit_bound is None or max_info[2] <= 0:
                continue

            eff_op = comp.__class__.__name__.upper()
            if not max_on_left:
                flip_map = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE", "EQ": "EQ"}
                eff_op = flip_map.get(eff_op, eff_op)
            if is_neg:
                neg_map = {"GT": "LTE", "GTE": "LT", "LT": "GTE", "LTE": "GT", "EQ": "NEQ"}
                eff_op = neg_map.get(eff_op, eff_op)
            if eff_op not in ("LTE", "LT", "EQ"):
                continue

            max_side = comp.left if max_on_left else comp.right
            while isinstance(max_side, (exp.Paren, exp.Cast, exp.TryCast)):
                max_side = max_side.this
            if isinstance(max_side, exp.Max):
                max_arg = max_side.this
                while isinstance(max_arg, (exp.Distinct, exp.Paren, exp.Cast, exp.TryCast)):
                    max_arg = max_arg.expressions[0] if isinstance(max_arg, exp.Distinct) and max_arg.expressions else max_arg.this
                if isinstance(max_arg, exp.Column):
                    m_key = ((max_arg.table or "").upper(), (max_arg.name or "").upper())
                    if m_key in sum_expr_alias_map or (not m_key[0] and ("", m_key[1]) in sum_expr_alias_map):
                        continue

            _, max_root, max_scale, max_offset = max_info
            raw_u = (lit_bound - max_offset) / max_scale
            for r_sib in _get_same_table_col_roots(max_root):
                m_spec = specs.setdefault(r_sib, ColumnSpec())
                if m_spec.column is None:
                    _fill_column_metadata(m_spec, r_sib, equiv, alias_to_table, schema)
                dt_low = (m_spec.data_type or (m_spec.column.data_type if m_spec.column else "") or "").lower()
                is_int_c = "int" in dt_low
                raw_s = str(int(raw_u) if (is_int_c or float(raw_u).is_integer()) else raw_u)
                u_val: Any = (
                    coerce_literal_for_column(m_spec.column, raw_s)
                    if m_spec.column is not None
                    else (int(raw_u) if is_int_c else float(raw_u))
                )
                if eff_op == "LT":
                    u_val = (int(u_val) - 1) if is_int_c else (float(u_val) - 1.0)
                m_spec.upper = safe_min(m_spec.upper, u_val) if m_spec.upper is not None else u_val
                if m_spec.lower is not None:
                    try:
                        if float(m_spec.lower) > float(m_spec.upper):
                            m_spec.lower = None
                    except (ValueError, TypeError):
                        pass
                _apply_single_column_numeric_check_bounds(m_spec)

        # Pass 2: Analyze SUM(expr) >= S / > S and SUM(col) >= K * MAX(col)
        reagg_inner_cols_for_sum = _get_reaggregated_inner_group_cols(ast)
        sum_min_row_count = 1
        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE)):
            if comp.find_ancestor((exp.Where, exp.Having)) is None:
                continue
            curr_p = comp
            is_neg_exists = False
            not_cnt = 0
            while curr_p.parent:
                if isinstance(curr_p.parent, exp.Not):
                    not_cnt += 1
                if (
                    isinstance(curr_p.parent, exp.Exists)
                    and curr_p.parent.parent
                    and isinstance(curr_p.parent.parent, exp.Not)
                ):
                    is_neg_exists = True
                    break
                curr_p = curr_p.parent
            if is_neg_exists:
                continue
            is_neg = (not_cnt % 2 == 1) ^ bool(comp.args.get("negate"))

            l_sum = _extract_sum_expr_info(comp.left)
            r_sum = _extract_sum_expr_info(comp.right)
            if l_sum is None and r_sum is None:
                continue
            sum_on_left = l_sum is not None
            sum_roots, sum_scale = l_sum if sum_on_left else r_sum
            other_side = comp.right if sum_on_left else comp.left

            eff_op = comp.__class__.__name__.upper()
            if not sum_on_left:
                flip_map = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE"}
                eff_op = flip_map.get(eff_op, eff_op)
            if is_neg:
                neg_map = {"GT": "LTE", "GTE": "LT", "LT": "GTE", "LTE": "GT"}
                eff_op = neg_map.get(eff_op, eff_op)
            if eff_op not in ("GT", "GTE") or sum_scale <= 0:
                continue

            other_agg = _resolve_agg_side(other_side)
            if (
                other_agg is not None
                and isinstance(other_agg[0], exp.Max)
                and other_agg[3] == 0.0
                and len(sum_roots) == 1
            ):
                _, max_root, max_scale, _ = other_agg
                sib_roots_0 = _get_same_table_col_roots(sum_roots[0])
                if max_root in sib_roots_0:
                    k_ratio = max_scale / sum_scale
                    if k_ratio > 1.0:
                        req_k = (
                            int(math.floor(round(k_ratio, 9))) + 1
                            if eff_op == "GT"
                            else int(math.ceil(round(k_ratio, 9)))
                        )
                        sum_min_row_count = max(sum_min_row_count, min(req_k, 100000))
                        for r_sib in sib_roots_0:
                            s_spec = specs.setdefault(r_sib, ColumnSpec())
                            if s_spec.column is None:
                                _fill_column_metadata(s_spec, r_sib, equiv, alias_to_table, schema)
                            s_spec.required = [10]
                            if s_spec.lower is not None:
                                try:
                                    if float(s_spec.lower) > 10.0:
                                        s_spec.lower = None
                                except (ValueError, TypeError):
                                    pass
                continue

            s_lit = _extract_num_lit(other_side)
            if s_lit is None or s_lit <= 0:
                continue

            u_floats: List[float] = []
            u_vals: List[Any] = []
            all_have_pos_upper = True
            for r_j in sum_roots:
                spec_j = specs.get(r_j)
                if spec_j is None or spec_j.upper is None:
                    all_have_pos_upper = False
                    break
                try:
                    u_f = float(spec_j.upper)
                except (ValueError, TypeError):
                    all_have_pos_upper = False
                    break
                if u_f <= 0:
                    all_have_pos_upper = False
                    break
                u_floats.append(u_f)
                u_vals.append(spec_j.upper)

            if not all_have_pos_upper:
                continue

            u_expr = sum_scale
            for u_f in u_floats:
                u_expr *= u_f
            if s_lit > u_expr:
                ratio = round(float(s_lit) / float(u_expr), 9)
                req_rows = (
                    int(math.floor(ratio)) + 1
                    if eff_op == "GT"
                    else int(math.ceil(ratio))
                )
                sum_min_row_count = max(sum_min_row_count, min(req_rows, 100000))
                if reagg_inner_cols_for_sum:
                    enc_sel = comp.find_ancestor(exp.Select)
                    group_node = enc_sel.args.get("group") if enc_sel else None
                    if group_node:
                        for gb_root in find_column_equivalence_roots(group_node, equiv, alias_to_table):
                            if gb_root[1].upper() in reagg_inner_cols_for_sum:
                                for gb_sib in _get_same_table_col_roots(gb_root):
                                    gb_spec = specs.setdefault(gb_sib, ColumnSpec())
                                    if gb_spec.column is None:
                                        _fill_column_metadata(gb_spec, gb_sib, equiv, alias_to_table, schema)
                                    gb_spec.reagg_group_size = max(
                                        gb_spec.reagg_group_size, min(req_rows, 100000)
                                    )
                for r_j, u_pin in zip(sum_roots, u_vals):
                    for r_sib in _get_same_table_col_roots(r_j):
                        sib_spec = specs.setdefault(r_sib, ColumnSpec())
                        if sib_spec.column is None:
                            _fill_column_metadata(sib_spec, r_sib, equiv, alias_to_table, schema)
                        sib_spec.required = [u_pin]
                        if sib_spec.lower is not None:
                            try:
                                if float(sib_spec.lower) > float(u_pin):
                                    sib_spec.lower = None
                                    _apply_single_column_numeric_check_bounds(sib_spec)
                            except (ValueError, TypeError):
                                pass

        # Pass 3: Skewed Extremum-Mean (MIN(col) <= L with AVG(col) >= A, or MAX(col) >= U with AVG(col) <= A)
        row_lower_by_root: Dict[Tuple[str, str], float] = {}
        row_upper_by_root: Dict[Tuple[str, str], float] = {}
        for where_node in ast.find_all(exp.Where):
            for btw in where_node.find_all(exp.Between):
                if btw.find_ancestor((exp.AggFunc, exp.Subquery)) is not None:
                    continue
                not_cnt_b = 0
                cp_b = btw.parent
                while cp_b and cp_b is not where_node:
                    if isinstance(cp_b, exp.Not):
                        not_cnt_b += 1
                    cp_b = cp_b.parent
                if (not_cnt_b % 2 == 1) ^ bool(btw.args.get("negate")):
                    continue
                b_col = btw.this
                while isinstance(b_col, (exp.Paren, exp.Cast, exp.TryCast)):
                    b_col = b_col.this
                if isinstance(b_col, exp.Column):
                    b_key = ((b_col.table or "").upper(), (b_col.name or "").upper())
                    if b_key in agg_alias_map or ("", b_key[1]) in agg_alias_map:
                        continue
                    b_alias = _resolve_col_alias_in_scope(b_col)
                    if b_alias and b_alias in alias_to_table:
                        b_root = equiv.find(col_key(b_alias, b_col.name))
                        low_lit = _extract_num_lit(btw.args.get("low"))
                        high_lit = _extract_num_lit(btw.args.get("high"))
                        if low_lit is not None:
                            row_lower_by_root[b_root] = max(row_lower_by_root.get(b_root, low_lit), low_lit)
                        if high_lit is not None:
                            row_upper_by_root[b_root] = min(row_upper_by_root.get(b_root, high_lit), high_lit)
            for w_comp in where_node.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE)):
                if w_comp.find_ancestor((exp.AggFunc, exp.Subquery)) is not None:
                    continue
                not_cnt_w = 0
                cp_w = w_comp.parent
                while cp_w and cp_w is not where_node:
                    if isinstance(cp_w, exp.Not):
                        not_cnt_w += 1
                    cp_w = cp_w.parent
                is_neg_w = (not_cnt_w % 2 == 1) ^ bool(w_comp.args.get("negate"))
                lw_u, rw_u = w_comp.left, w_comp.right
                while isinstance(lw_u, (exp.Paren, exp.Cast, exp.TryCast)):
                    lw_u = lw_u.this
                while isinstance(rw_u, (exp.Paren, exp.Cast, exp.TryCast)):
                    rw_u = rw_u.this
                c_side: Optional[exp.Column] = None
                lit_w: Optional[float] = None
                col_left_w = True
                if isinstance(lw_u, exp.Column) and _extract_num_lit(rw_u) is not None:
                    c_side, lit_w, col_left_w = lw_u, _extract_num_lit(rw_u), True
                elif isinstance(rw_u, exp.Column) and _extract_num_lit(lw_u) is not None:
                    c_side, lit_w, col_left_w = rw_u, _extract_num_lit(lw_u), False
                if c_side is None or lit_w is None:
                    continue
                c_key = ((c_side.table or "").upper(), (c_side.name or "").upper())
                if (
                    c_key in agg_alias_map
                    or ("", c_key[1]) in agg_alias_map
                    or c_key in sum_expr_alias_map
                    or ("", c_key[1]) in sum_expr_alias_map
                ):
                    continue
                c_alias = _resolve_col_alias_in_scope(c_side)
                if not c_alias or c_alias not in alias_to_table:
                    continue
                c_st = schema.find_table(alias_to_table[c_alias])
                if not c_st or not schema.find_column(c_st, c_side.name):
                    continue
                c_root = equiv.find(col_key(c_alias, c_side.name))
                op_w = w_comp.__class__.__name__.upper()
                if not col_left_w:
                    flip_w = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE"}
                    op_w = flip_w.get(op_w, op_w)
                if is_neg_w:
                    neg_w = {"GT": "LTE", "GTE": "LT", "LT": "GTE", "LTE": "GT"}
                    op_w = neg_w.get(op_w, op_w)
                if op_w in ("GTE", "GT"):
                    row_lower_by_root[c_root] = max(row_lower_by_root.get(c_root, lit_w), lit_w)
                elif op_w in ("LTE", "LT"):
                    row_upper_by_root[c_root] = min(row_upper_by_root.get(c_root, lit_w), lit_w)

        min_upper_by_root: Dict[Tuple[str, str], float] = {}
        max_upper_by_root: Dict[Tuple[str, str], float] = {}
        max_lower_by_root: Dict[Tuple[str, str], float] = {}
        avg_lower_by_root: Dict[Tuple[str, str], Tuple[float, str]] = {}
        avg_upper_by_root: Dict[Tuple[str, str], Tuple[float, str]] = {}

        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
            if comp.find_ancestor((exp.Where, exp.Having)) is None:
                continue
            curr_p = comp
            is_neg_exists = False
            not_cnt = 0
            while curr_p.parent:
                if isinstance(curr_p.parent, exp.Not):
                    not_cnt += 1
                if (
                    isinstance(curr_p.parent, exp.Exists)
                    and curr_p.parent.parent
                    and isinstance(curr_p.parent.parent, exp.Not)
                ):
                    is_neg_exists = True
                    break
                curr_p = curr_p.parent
            if is_neg_exists:
                continue
            is_neg = (not_cnt % 2 == 1) ^ bool(comp.args.get("negate"))

            l_agg = _resolve_agg_side(comp.left)
            r_agg = _resolve_agg_side(comp.right)
            l_lit = _extract_num_lit(comp.left)
            r_lit = _extract_num_lit(comp.right)
            if not ((l_agg is not None and r_lit is not None) or (r_agg is not None and l_lit is not None)):
                continue
            agg_info = l_agg if l_agg is not None else r_agg
            lit_b = r_lit if l_agg is not None else l_lit
            agg_on_left = l_agg is not None
            agg_fn, agg_root, agg_scale, agg_off = agg_info
            if agg_scale <= 0 or lit_b is None:
                continue
            scaled_v = (lit_b - agg_off) / agg_scale
            eff_op = comp.__class__.__name__.upper()
            if not agg_on_left:
                flip_map = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE", "EQ": "EQ"}
                eff_op = flip_map.get(eff_op, eff_op)
            if is_neg:
                neg_map = {"GT": "LTE", "GTE": "LT", "LT": "GTE", "LTE": "GT", "EQ": "NEQ"}
                eff_op = neg_map.get(eff_op, eff_op)

            if isinstance(agg_fn, exp.Min) and eff_op in ("LTE", "LT", "EQ"):
                min_upper_by_root[agg_root] = min(min_upper_by_root.get(agg_root, scaled_v), scaled_v)
            elif isinstance(agg_fn, exp.Max):
                if eff_op in ("LTE", "LT", "EQ"):
                    max_upper_by_root[agg_root] = min(max_upper_by_root.get(agg_root, scaled_v), scaled_v)
                if eff_op in ("GTE", "GT", "EQ"):
                    max_lower_by_root[agg_root] = max(max_lower_by_root.get(agg_root, scaled_v), scaled_v)
            elif isinstance(agg_fn, exp.Avg):
                if eff_op in ("GTE", "GT"):
                    prev_a = avg_lower_by_root.get(agg_root)
                    if prev_a is None or scaled_v > prev_a[0]:
                        avg_lower_by_root[agg_root] = (scaled_v, eff_op)
                elif eff_op in ("LTE", "LT"):
                    prev_a = avg_upper_by_root.get(agg_root)
                    if prev_a is None or scaled_v < prev_a[0]:
                        avg_upper_by_root[agg_root] = (scaled_v, eff_op)

        skew_min_row_count = 1
        skew_roots = (set(min_upper_by_root.keys()) & set(avg_lower_by_root.keys())) | (
            set(max_lower_by_root.keys()) & set(avg_upper_by_root.keys())
        )
        for sk_root in skew_roots:
            sk_spec = specs.setdefault(sk_root, ColumnSpec())
            if sk_spec.column is None:
                _fill_column_metadata(sk_spec, sk_root, equiv, alias_to_table, schema)
            dt_sk = (sk_spec.data_type or (sk_spec.column.data_type if sk_spec.column else "") or "").lower()
            is_int_sk = "int" in dt_sk

            def _coerce_sk(v_num: float) -> Any:
                raw_str = str(int(v_num) if (is_int_sk or float(v_num).is_integer()) else v_num)
                if sk_spec.column is not None:
                    return coerce_literal_for_column(sk_spec.column, raw_str)
                return int(v_num) if is_int_sk else float(v_num)

            if sk_root in min_upper_by_root and sk_root in avg_lower_by_root:
                l_v = min_upper_by_root[sk_root]
                if sk_root in row_lower_by_root:
                    l_v = max(l_v, row_lower_by_root[sk_root])
                u_v = row_upper_by_root.get(sk_root, max_upper_by_root.get(sk_root))
                if sk_root in row_upper_by_root and sk_root in max_upper_by_root:
                    u_v = min(row_upper_by_root[sk_root], max_upper_by_root[sk_root])
                a_v, avg_op = avg_lower_by_root[sk_root]
                if u_v is not None and l_v < a_v < u_v:
                    ratio_sk = round((float(u_v) - float(l_v)) / (float(u_v) - float(a_v)), 9)
                    req_n = (
                        int(math.floor(ratio_sk)) + 1
                        if avg_op == "GT"
                        else int(math.ceil(ratio_sk))
                    )
                    req_n = min(max(req_n, 2), 100000)
                    skew_min_row_count = max(skew_min_row_count, req_n)
                    l_c, u_c = _coerce_sk(l_v), _coerce_sk(u_v)
                    sk_spec.required = [l_c] + [u_c] * (req_n - 1)
                    sk_spec.lower = None
                    sk_spec.upper = None
            elif sk_root in max_lower_by_root and sk_root in avg_upper_by_root:
                u_v = max_lower_by_root[sk_root]
                l_v = row_lower_by_root.get(sk_root)
                a_v, avg_op = avg_upper_by_root[sk_root]
                if l_v is not None and l_v < a_v < u_v:
                    ratio_sk = round((float(u_v) - float(l_v)) / (float(a_v) - float(l_v)), 9)
                    req_n = (
                        int(math.floor(ratio_sk)) + 1
                        if avg_op == "LT"
                        else int(math.ceil(ratio_sk))
                    )
                    req_n = min(max(req_n, 2), 100000)
                    skew_min_row_count = max(skew_min_row_count, req_n)
                    u_c, l_c = _coerce_sk(u_v), _coerce_sk(l_v)
                    sk_spec.required = [u_c] + [l_c] * (req_n - 1)
                    sk_spec.lower = None
                    sk_spec.upper = None

        if sum_min_row_count > 1 or skew_min_row_count > 1:
            min_row_count = max(min_row_count, sum_min_row_count, skew_min_row_count)
        elif z3_row_count > 1:
            min_row_count = max(min_row_count, min(z3_row_count, 100000))

        for comp in ast.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
            if comp.find_ancestor((exp.Where, exp.Having, exp.Join)) is None:
                continue
            curr_p = comp
            is_neg = False
            not_cnt = 0
            while curr_p.parent:
                if isinstance(curr_p.parent, exp.Not):
                    not_cnt += 1
                if (
                    isinstance(curr_p.parent, exp.Exists)
                    and curr_p.parent.parent
                    and isinstance(curr_p.parent.parent, exp.Not)
                ):
                    is_neg = True
                    break
                curr_p = curr_p.parent
            if is_neg or (not_cnt % 2 == 1):
                continue

            l_unwrapped = comp.left
            while isinstance(l_unwrapped, (exp.Paren, exp.Cast, exp.TryCast)):
                l_unwrapped = l_unwrapped.this
            r_unwrapped = comp.right
            while isinstance(r_unwrapped, (exp.Paren, exp.Cast, exp.TryCast)):
                r_unwrapped = r_unwrapped.this

            l_diff = _resolve_diff_side(l_unwrapped)
            r_diff = _resolve_diff_side(r_unwrapped)
            l_lit = _extract_num_lit(l_unwrapped)
            r_lit = _extract_num_lit(r_unwrapped)
            if (l_diff is not None and r_lit is not None) or (r_diff is not None and l_lit is not None):
                d_pos_root, d_neg_root, d_off = l_diff if l_diff is not None else r_diff
                lit_bound = r_lit if l_diff is not None else l_lit
                diff_op = comp.__class__.__name__.upper()
                if l_diff is None:
                    flip_map = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE", "EQ": "EQ"}
                    diff_op = flip_map.get(diff_op, diff_op)
                if diff_op in ("LT", "LTE"):
                    d_pos_root, d_neg_root, d_off = d_neg_root, d_pos_root, -d_off
                    lit_bound = -lit_bound
                    diff_op = "GT" if diff_op == "LT" else "GTE"
                if diff_op in ("GT", "GTE"):
                    req_diff = float(lit_bound) - d_off
                    if req_diff > 0:
                        spec_pos = specs.setdefault(d_pos_root, ColumnSpec())
                        if spec_pos.column is None:
                            _fill_column_metadata(spec_pos, d_pos_root, equiv, alias_to_table, schema)
                        spec_neg = specs.setdefault(d_neg_root, ColumnSpec())
                        if spec_neg.column is None:
                            _fill_column_metadata(spec_neg, d_neg_root, equiv, alias_to_table, schema)
                        if not spec_pos.is_temporal and not spec_neg.is_temporal:
                            if not spec_neg.required and spec_neg.lower is None and spec_neg.upper is None:
                                spec_neg.lower = 1
                            neg_nums = [
                                float(v) for v in spec_neg.required
                                if isinstance(v, (int, float)) and not isinstance(v, bool)
                            ]
                            if neg_nums:
                                base_neg = max(neg_nums) + 10.0
                            elif spec_neg.lower is not None:
                                try:
                                    base_neg = float(spec_neg.lower) + 10.0
                                except (ValueError, TypeError):
                                    base_neg = 1000.0
                            else:
                                base_neg = 1000.0
                            target_pos_low = int(math.ceil(base_neg + req_diff)) + 50
                            if not spec_pos.required:
                                spec_pos.lower = (
                                    safe_max(spec_pos.lower, target_pos_low)
                                    if spec_pos.lower is not None
                                    else target_pos_low
                                )

            outer_col: Optional[exp.Column] = None
            agg_info: Optional[Tuple[exp.AggFunc, Tuple[str, str], float, float]] = None
            outer_on_left = True

            r_agg = _resolve_agg_side(r_unwrapped)
            l_agg = _resolve_agg_side(l_unwrapped)
            if isinstance(l_unwrapped, exp.Column) and r_agg is not None and l_agg is None:
                outer_col, agg_info, outer_on_left = l_unwrapped, r_agg, True
            elif isinstance(r_unwrapped, exp.Column) and l_agg is not None and r_agg is None:
                outer_col, agg_info, outer_on_left = r_unwrapped, l_agg, False
            elif (
                r_agg is not None
                and l_agg is not None
                and isinstance(r_unwrapped, exp.Subquery)
                and not isinstance(l_unwrapped, exp.Subquery)
            ):
                parsed_l = _parse_scaled_agg_expr(l_unwrapped)
                if parsed_l is not None:
                    outer_col, agg_info, outer_on_left = parsed_l[1], r_agg, True
                else:
                    outer_col = exp.Column(
                        this=exp.Identifier(this=l_agg[1][1]),
                        table=exp.Identifier(this=l_agg[1][0]),
                    )
                    agg_info, outer_on_left = r_agg, True
            elif (
                l_agg is not None
                and r_agg is not None
                and isinstance(l_unwrapped, exp.Subquery)
                and not isinstance(r_unwrapped, exp.Subquery)
            ):
                parsed_r = _parse_scaled_agg_expr(r_unwrapped)
                if parsed_r is not None:
                    outer_col, agg_info, outer_on_left = parsed_r[1], l_agg, False
                else:
                    outer_col = exp.Column(
                        this=exp.Identifier(this=r_agg[1][1]),
                        table=exp.Identifier(this=r_agg[1][0]),
                    )
                    agg_info, outer_on_left = l_agg, False

            if outer_col is None or agg_info is None:
                continue

            outer_key = ((outer_col.table or "").upper(), (outer_col.name or "").upper())
            mapped_outer = win_or_col_alias_map.get(outer_key) or (
                win_or_col_alias_map.get(("", outer_key[1])) if not outer_key[0] else None
            )
            if mapped_outer is not None:
                outer_alias, outer_col_name = mapped_outer
            else:
                outer_alias = _resolve_col_alias_in_scope(outer_col)
                outer_col_name = outer_col.name
            if not outer_alias or outer_alias not in alias_to_table:
                continue
            outer_st = schema.find_table(alias_to_table[outer_alias])
            if not outer_st or not schema.find_column(outer_st, outer_col_name):
                continue

            outer_root = equiv.find(col_key(outer_alias, outer_col_name))
            agg_node, inner_root, scale, offset = agg_info
            if outer_root == inner_root:
                continue
            inner_alias_key = inner_root[0]
            inner_st = schema.find_table(alias_to_table.get(inner_alias_key, inner_alias_key))
            eff_op = comp.__class__.__name__.upper()
            if not outer_on_left:
                flip_map = {"GT": "LT", "GTE": "LTE", "LT": "GT", "LTE": "GTE", "EQ": "EQ"}
                eff_op = flip_map.get(eff_op, eff_op)

            if (
                outer_st
                and inner_st
                and outer_st.upper() == inner_st.upper()
                and outer_col_name.upper() == inner_root[1].upper()
            ):
                shares_correlation_col = any(
                    equiv.find(col_key(outer_alias, c.name)) == equiv.find(col_key(inner_alias_key, c.name))
                    for c in schema.tables[outer_st].columns
                )
                if not shares_correlation_col and not (isinstance(agg_node, exp.Avg) and eff_op in ("GT", "GTE", "LT", "LTE")):
                    continue

            spec_inner = specs.setdefault(inner_root, ColumnSpec())
            if spec_inner.column is None:
                _fill_column_metadata(spec_inner, inner_root, equiv, alias_to_table, schema)
            spec_outer = specs.setdefault(outer_root, ColumnSpec())
            if spec_outer.column is None:
                _fill_column_metadata(spec_outer, outer_root, equiv, alias_to_table, schema)

            def _to_float_list(vals: List[Any]) -> List[float]:
                out_f: List[float] = []
                for v in vals:
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        out_f.append(float(v))
                    elif isinstance(v, str) and v.lstrip("-").replace(".", "", 1).isdigit():
                        out_f.append(float(v))
                return out_f

            outer_req_nums = _to_float_list(spec_outer.required)

            if not spec_inner.required:
                v_inner = 10.0
                if eff_op in ("LT", "LTE") and scale * v_inner + offset <= 5.0 and scale > 0:
                    v_inner = max(10.0, float(math.ceil((20.0 - offset) / scale)))
                if outer_req_nums and scale > 0:
                    if eff_op in ("GT", "GTE"):
                        upper_for_inner = (max(outer_req_nums) - offset) / scale
                        if v_inner >= upper_for_inner:
                            v_inner = (
                                max(1.0, float(math.floor(upper_for_inner - 2.0)))
                                if upper_for_inner > 2.0
                                else float(math.floor(upper_for_inner - 2.0))
                            )
                    elif eff_op in ("LT", "LTE"):
                        lower_for_inner = (min(outer_req_nums) - offset) / scale
                        if v_inner <= lower_for_inner:
                            v_inner = float(math.ceil(lower_for_inner + 2.0))
                if spec_inner.lower is not None and spec_inner.upper is not None:
                    try:
                        v_inner = (float(spec_inner.lower) + float(spec_inner.upper)) / 2.0
                    except (ValueError, TypeError):
                        pass
                elif spec_inner.lower is not None:
                    try:
                        v_inner = max(v_inner, float(spec_inner.lower) + 1.0)
                    except (ValueError, TypeError):
                        pass
                elif spec_inner.upper is not None:
                    try:
                        v_inner = min(v_inner, float(spec_inner.upper) - 1.0)
                    except (ValueError, TypeError):
                        pass
                is_int_inner = bool(spec_inner.column and "int" in (spec_inner.data_type or "").lower())
                is_text_inner = bool(spec_inner.column and spec_inner.column.is_text)
                v_inner_coerced = int(round(v_inner)) if (is_int_inner or is_text_inner or float(v_inner).is_integer()) else v_inner
                if spec_inner.must_be_unique:
                    cnt_inner = max(3, min_row_count)
                    raw_inner_list = [v_inner_coerced + k for k in range(cnt_inner)]
                else:
                    raw_inner_list = [v_inner_coerced]
                spec_inner.required = [str(v) if is_text_inner else v for v in raw_inner_list]
                if (
                    outer_st
                    and inner_st
                    and outer_st.upper() == inner_st.upper()
                    and (isinstance(l_unwrapped, exp.Subquery) or isinstance(r_unwrapped, exp.Subquery))
                ):
                    win_target_cols = {(a.upper(), c.upper()) for a, c in win_or_col_alias_map.values()}
                    for sib_a, sib_tn in alias_to_table.items():
                        if (
                            sib_tn.upper() == inner_st.upper()
                            and (sib_a.upper(), inner_root[1].upper()) not in win_target_cols
                        ):
                            sib_root = equiv.find(col_key(sib_a, inner_root[1]))
                            if sib_root not in (inner_root, outer_root):
                                sib_spec = specs.setdefault(sib_root, ColumnSpec())
                                if sib_spec.column is None:
                                    _fill_column_metadata(sib_spec, sib_root, equiv, alias_to_table, schema)
                                if not sib_spec.required and sib_spec.lower is None and sib_spec.upper is None:
                                    sib_spec.required = list(spec_inner.required)

            inner_nums = _to_float_list(spec_inner.required)
            if not inner_nums:
                continue
            v_min, v_max = min(inner_nums), max(inner_nums)
            M = max(1, min_row_count)
            if isinstance(agg_node, exp.Sum):
                agg_min = scale * min(v_min, M * v_min) + offset
                agg_max = scale * max(v_max, M * v_max) + offset
            else:
                agg_min = scale * v_min + offset
                agg_max = scale * v_max + offset

            if eff_op in ("GT", "GTE"):
                target_low = int(math.floor(agg_max)) + 1 if eff_op == "GT" else int(math.ceil(agg_max))
                if spec_outer.upper is None:
                    target_low += 10
                    if spec_outer.column and spec_outer.column.is_text and target_low > 0:
                        k_pow = max(1, int(math.floor(math.log10(max(1, target_low)))))
                        nine_bound = 9 * (10 ** k_pow)
                        if nine_bound < target_low:
                            nine_bound *= 10
                        if spec_outer.char_limit is None or len(str(nine_bound)) <= spec_outer.char_limit:
                            target_low = max(target_low, nine_bound)
                if spec_outer.required:
                    spec_outer.required = [
                        v for v in spec_outer.required
                        if _to_float_list([v]) and (_to_float_list([v])[0] > agg_max if eff_op == "GT" else _to_float_list([v])[0] >= agg_max)
                    ]
                if not spec_outer.required:
                    spec_outer.lower = safe_max(spec_outer.lower, target_low) if spec_outer.lower is not None else target_low
            elif eff_op in ("LT", "LTE"):
                target_high = int(math.ceil(agg_min)) - 1 if eff_op == "LT" else int(math.floor(agg_min))
                if spec_outer.required:
                    spec_outer.required = [
                        v for v in spec_outer.required
                        if _to_float_list([v]) and (_to_float_list([v])[0] < agg_min if eff_op == "LT" else _to_float_list([v])[0] <= agg_min)
                    ]
                if not spec_outer.required:
                    spec_outer.upper = safe_min(spec_outer.upper, target_high) if spec_outer.upper is not None else target_high
            elif eff_op == "EQ" and not spec_outer.required:
                is_int_outer = bool(spec_outer.column and "int" in (spec_outer.data_type or "").lower())
                val_max = int(round(agg_max)) if (is_int_outer or float(agg_max).is_integer()) else agg_max
                val_min = int(round(agg_min)) if (is_int_outer or float(agg_min).is_integer()) else agg_min
                spec_outer.required = [val_max] if val_max == val_min else [val_max, val_min]

    # ── Sub-step 5: Parameter overrides (attack strategy injections) ──
    # External callers can force specific values for specific columns.
    # This overrides any previously collected constraints for that class.
    # When a scalar value is injected for a table that appears under multiple
    # non-equated self-join aliases on a unique/PK or strictly unequal column,
    # apply the scalar requirement to the primary alias root and disallow the
    # duplicate value on sibling roots so self-joins do not collapse into 1 row.
    if value_injections:
        strict_ineq_root_pairs: Set[Tuple[Tuple[str, str], Tuple[str, str]]] = set()
        if ast:
            for comp in ast.find_all((exp.NEQ, exp.LT, exp.GT)):
                if isinstance(comp.left, exp.Column) and isinstance(comp.right, exp.Column):
                    lt = _resolve_col_alias_in_scope(comp.left)
                    rt = _resolve_col_alias_in_scope(comp.right)
                    if lt in alias_to_table and rt in alias_to_table:
                        rl = equiv.find(col_key(lt, comp.left.name))
                        rr = equiv.find(col_key(rt, comp.right.name))
                        if rl != rr:
                            strict_ineq_root_pairs.add((rl, rr))
                            strict_ineq_root_pairs.add((rr, rl))

        for (tbl, col_name), val in value_injections.items():
            if isinstance(val, (list, tuple)):
                min_row_count = max(min_row_count, len(val))
            distinct_roots: List[Tuple[str, str]] = []
            for alias, t_name in alias_to_table.items():
                if t_name.upper() == tbl.upper():
                    root = equiv.find(col_key(alias, col_name))
                    if root not in distinct_roots:
                        distinct_roots.append(root)

            if isinstance(val, (list, tuple)) or len(distinct_roots) <= 1:
                for root in distinct_roots:
                    spec = specs.setdefault(root, ColumnSpec())
                    if isinstance(val, (list, tuple)):
                        spec.required = list(val)
                    else:
                        spec.required = [val]
                    spec.lower = None
                    spec.upper = None
                    spec.col_bounds = []
            else:
                first_root = distinct_roots[0]
                first_spec = specs.setdefault(first_root, ColumnSpec())
                has_strict_ineq = any(
                    (r1, r2) in strict_ineq_root_pairs
                    for r1 in distinct_roots
                    for r2 in distinct_roots
                    if r1 != r2
                )
                if first_spec.must_be_unique or has_strict_ineq:
                    first_spec.required = [val]
                    first_spec.lower = None
                    first_spec.upper = None
                    first_spec.col_bounds = []
                    for other_root in distinct_roots[1:]:
                        other_spec = specs.setdefault(other_root, ColumnSpec())
                        other_spec.disallowed.add(val)
                        other_spec.required = [v for v in other_spec.required if v != val]
                else:
                    for root in distinct_roots:
                        spec = specs.setdefault(root, ColumnSpec())
                        spec.required = [val]
                        spec.lower = None
                        spec.upper = None
                        spec.col_bounds = []

    for root in cond_multi_roots:
        spec = specs.get(root)
        if spec and len(spec.required) > 1:
            min_row_count = max(min_row_count, len(spec.required))

    # When a self-joined table has a PK/UNIQUE column with a shared multi-row `required`
    # sequence across its aliases (e.g. from a self-offset comparison like `ABS(a.id - b.id) = 1`),
    # the first alias materializes all rows for those PK/UNIQUE values while subsequent aliases
    # are deduplicated on PK/UNIQUE. Synchronize any per-alias single-value `required` specs
    # on other columns of the same table into a multi-row sequence `[v_a, v_b, ...]` so each
    # materialized row receives the required value of its corresponding self-join alias.
    aliases_by_table: Dict[str, List[str]] = {}
    for alias, t_name in alias_to_table.items():
        table_key = schema.find_table(t_name)
        if table_key:
            aliases_by_table.setdefault(table_key, []).append(alias)

    for table_key, same_aliases in aliases_by_table.items():
        if len(same_aliases) <= 1:
            continue
        t_obj = schema.tables[table_key]
        unique_cols = [c for c in t_obj.columns if c.is_primary_key or c.is_unique]
        has_shared_multi_unique = False
        for u_col in unique_cols:
            u_reqs = [
                specs[equiv.find(col_key(a, u_col.name))].required
                for a in same_aliases
                if equiv.find(col_key(a, u_col.name)) in specs
            ]
            if (
                len(u_reqs) == len(same_aliases)
                and len(u_reqs[0]) >= len(same_aliases)
                and all(r == u_reqs[0] for r in u_reqs[1:])
            ):
                has_shared_multi_unique = True
                break
        if not has_shared_multi_unique:
            continue

        for col in t_obj.columns:
            if col.is_primary_key or col.is_unique:
                continue
            alias_roots = [equiv.find(col_key(a, col.name)) for a in same_aliases]
            alias_specs = [specs.get(r) for r in alias_roots]
            if all(s is not None and len(s.required) == 1 for s in alias_specs):
                per_alias_vals = [s.required[0] for s in alias_specs]
                if len({str(v) for v in per_alias_vals}) > 1:
                    for s in alias_specs:
                        s.required = list(per_alias_vals)
                    min_row_count = max(min_row_count, len(per_alias_vals))

    # Ensure sibling FK columns referencing the same parent column do not accidentally
    # receive identical values when one sibling has explicit required values and the
    # other is in a separate equivalence class.
    for alias, t_name in alias_to_table.items():
        table_key = schema.find_table(t_name)
        if not table_key:
            continue
        fks_by_target: Dict[Tuple[str, str], List[str]] = {}
        for fk in schema.tables[table_key].foreign_keys:
            ref_t = schema.find_table(fk.reference_table) or fk.reference_table
            fks_by_target.setdefault((ref_t.upper(), fk.reference_column.upper()), []).append(fk.column_name)
        for fk_cols in fks_by_target.values():
            if len(fk_cols) > 1:
                for c1 in fk_cols:
                    r1 = equiv.find(col_key(alias, c1))
                    spec1 = specs.get(r1)
                    if not spec1 or not spec1.required:
                        continue
                    for c2 in fk_cols:
                        if c1.upper() == c2.upper():
                            continue
                        r2 = equiv.find(col_key(alias, c2))
                        if r1 != r2:
                            spec2 = specs.setdefault(r2, ColumnSpec())
                            for req_v in spec1.required:
                                if req_v is not None and req_v not in spec2.required:
                                    spec2.disallowed.add(req_v)

    return specs, min_row_count


# Backward-compatibility alias
build_column_specs = analyze_constraints_and_cardinality
