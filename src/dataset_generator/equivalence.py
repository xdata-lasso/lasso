"""
Phase 0: Equivalence Class Construction
=========================================

Determines which columns must share the same generated value domain by
unifying them through:
  1. Explicit JOIN ON pairs   (e.g. ``A.id = B.a_id``)
  2. Implicit WHERE joins     (e.g. ``WHERE A.id = B.a_id``)
  3. Foreign key declarations from the DDL schema
  4. Alias ↔ base-table column identity
  5. Set-operation (UNION/INTERSECT/EXCEPT) positional alignment

The result is a UnionFind structure where columns in the same equivalence
class will receive the same generated values, guaranteeing referential
consistency without post-hoc patching.
"""

from typing import Any, Dict, List, Optional, Set, Tuple

import sqlglot.expressions as exp

from dataset_generator.types import SymbolTable, UnionFind, col_key
from models import Schema


def find_unfiltered_fk_antijoin_null_cols(
    schema: Schema,
    ast: Any,
    targets: List[Tuple[str, str]],
) -> Tuple[Set[Tuple[str, str]], Set[str]]:
    """
    Identify nullable child FK columns `(outer_alias, fk_col)` that are correlated
    against their referenced parent table inside a negated subquery (`NOT EXISTS` /
    `NOT IN`) that has no additional filter predicates on the parent table.

    By relational referential integrity ($R[A] \\setminus \\{\\text{NULL}\\} \\subseteq S[B]$),
    any tuple $r \\in R$ with $r.A \\neq \\text{NULL}$ must have a matching parent tuple
    $s \\in S$ with $s.B = r.A$. Consequently, an unfiltered anti-join
    $\\neg \\exists s \\in S (r.A = s.B)$ can only be satisfied in a valid database state
    when $r.A \\text{ IS NULL}$.
    """
    null_cols: Set[Tuple[str, str]] = set()
    parent_tables: Set[str] = set()
    if not ast or not targets:
        return null_cols, parent_tables

    target_map = {a.upper(): t.upper() for a, t in targets}

    def _resolve_outer(t_str: str, c_str: str) -> str:
        t_up = (t_str or "").upper()
        if t_up and t_up in target_map:
            return t_up
        if t_up:
            for a, t_name in targets:
                if t_name.upper() == t_up:
                    return a.upper()
        if not t_up:
            for a, t_name in targets:
                st = schema.find_table(t_name)
                if st and schema.find_column(st, c_str):
                    return a.upper()
        return ""

    def _flatten_and(expr: exp.Expression) -> List[exp.Expression]:
        curr = expr
        while isinstance(curr, exp.Paren):
            curr = curr.this
        if isinstance(curr, exp.And):
            return _flatten_and(curr.left) + _flatten_and(curr.right)
        return [curr]

    for ex_node in ast.find_all(exp.Exists):
        curr = ex_node
        not_cnt = 0
        while curr.parent and not isinstance(curr.parent, (exp.Select, exp.Where, exp.Having)):
            if isinstance(curr.parent, exp.Not):
                not_cnt += 1
            curr = curr.parent
        if not_cnt % 2 != 1:
            continue

        sel = ex_node.this.this if isinstance(ex_node.this, exp.Subquery) else ex_node.this
        if (
            not isinstance(sel, exp.Select)
            or sel.args.get("joins")
            or sel.args.get("having")
            or sel.args.get("group")
        ):
            continue

        from_clause = sel.args.get("from_")
        from_tables = (
            [from_clause.this] + list(from_clause.expressions or [])
            if from_clause and from_clause.this
            else []
        )
        if len(from_tables) != 1 or not isinstance(from_tables[0], exp.Table):
            continue

        inner_t_node = from_tables[0]
        inner_st = schema.find_table(inner_t_node.name)
        if not inner_st:
            continue
        inner_alias_up = (inner_t_node.alias or inner_t_node.name).upper()
        inner_name_up = inner_t_node.name.upper()

        where_node = sel.args.get("where")
        if not where_node or not where_node.this:
            continue
        conjuncts = _flatten_and(where_node.this)
        if not conjuncts:
            continue

        matched_null_cols: List[Tuple[str, str]] = []
        all_valid_fk_eq = True
        for c_expr in conjuncts:
            if (
                not isinstance(c_expr, exp.EQ)
                or not isinstance(c_expr.left, exp.Column)
                or not isinstance(c_expr.right, exp.Column)
            ):
                all_valid_fk_eq = False
                break
            l_col, r_col = c_expr.left, c_expr.right
            l_t = (l_col.table or "").upper()
            r_t = (r_col.table or "").upper()
            l_is_inner = (l_t in (inner_alias_up, inner_name_up)) or (
                not l_t
                and schema.find_column(inner_st, l_col.name) is not None
                and r_t not in ("", inner_alias_up, inner_name_up)
            )
            r_is_inner = (r_t in (inner_alias_up, inner_name_up)) or (
                not r_t
                and schema.find_column(inner_st, r_col.name) is not None
                and l_t not in ("", inner_alias_up, inner_name_up)
            )
            if l_is_inner and not r_is_inner:
                inner_c, outer_c = l_col, r_col
            elif r_is_inner and not l_is_inner:
                inner_c, outer_c = r_col, l_col
            else:
                all_valid_fk_eq = False
                break

            outer_a = _resolve_outer(outer_c.table or "", outer_c.name)
            if not outer_a or outer_a not in target_map:
                all_valid_fk_eq = False
                break
            outer_st = schema.find_table(target_map[outer_a])
            outer_col_obj = schema.find_column(outer_st, outer_c.name) if outer_st else None
            if not outer_st or not outer_col_obj:
                all_valid_fk_eq = False
                break

            pk_cols = [col for col in schema.tables[outer_st].columns if col.is_primary_key]
            can_be_null = outer_col_obj.is_nullable or (
                outer_col_obj.is_primary_key
                and not getattr(outer_col_obj, "explicit_not_null", False)
                and len(pk_cols) > 1
            )
            if not can_be_null:
                all_valid_fk_eq = False
                break

            has_matching_fk = any(
                fk.column_name.upper() == outer_c.name.upper()
                and schema.find_table(fk.reference_table) == inner_st
                and fk.reference_column.upper() == inner_c.name.upper()
                for fk in schema.tables[outer_st].foreign_keys
            )
            if not has_matching_fk:
                all_valid_fk_eq = False
                break
            matched_null_cols.append(col_key(outer_a, outer_c.name))

        if all_valid_fk_eq and matched_null_cols:
            null_cols.update(matched_null_cols)
            parent_tables.add(inner_st.upper())

    return null_cols, parent_tables


def build_equivalence_classes(
    schema: Schema, parsed_query: Dict[str, Any], omit_aliases: List[str] = None
) -> Tuple[UnionFind, List[Tuple[str, str]], Dict[str, str]]:
    """
    Phase 0: Build the union-find equivalence structure and symbol table.
    """
    """
    Phase 0: Build the union-find equivalence structure.

    Unifies columns that must share the same value domain via:
      1. Explicit JOIN ON pairs  (e.g. ``A.id = B.a_id``)
      2. Implicit WHERE joins    (e.g. ``WHERE A.id = B.a_id``)
      3. Foreign key declarations from the DDL schema
      4. Alias ↔ base-table column identity
      5. Set-operation (UNION/INTERSECT/EXCEPT) positional alignment

    Also discovers all tables referenced by the query (including FK parent
    tables chased transitively) so that we know which tables need rows.

    Args:
        schema:        The relational schema (tables, columns, FKs, constraints).
        parsed_query:  Dict produced by the query parser (AST, joins, literals, etc.).
        omit_aliases:  Optional list of aliases whose tables should NOT get rows
                       (used by attack strategies that want to exclude subquery tables).

    Returns:
        equiv:          UnionFind mapping (alias, col) → equivalence class root.
        targets:        Ordered list of (alias, table_name) pairs to generate data for.
        alias_to_table: Dict mapping each alias → its resolved schema table name.
    """
    equiv = UnionFind()

    # ── Step 1: Discover all tables referenced in the query ──
    # Walk the AST to find Table nodes; fall back to parsed_query["tables"] dict.
    targets = []
    referenced = set()
    ast = parsed_query.get("ast")
    if ast:
        cte_names = {
            (cte.alias or "").upper()
            for cte in ast.find_all(exp.CTE)
            if cte.alias
        }
        for t in ast.find_all(exp.Table):
            if t.name.upper() in ("DUAL",):
                continue
            if t.name.upper() in cte_names:
                continue

            curr = t
            inside_negated_subquery = False
            while curr.parent:
                p = curr.parent
                if isinstance(p, (exp.Exists, exp.In)) and p.parent and isinstance(p.parent, exp.Not):
                    inside_negated_subquery = True
                    break
                curr = p
            if inside_negated_subquery:
                continue

            alias = (t.alias or t.name).upper()
            t_name = t.name.upper()
            if schema.find_table(t_name):
                if (alias, t_name) not in targets:
                    targets.append((alias, t_name))
                referenced.add(t_name)
    if not targets:
        for t in parsed_query.get("tables", []):
            if t.get("name", "").upper() in ("DUAL",):
                continue
            alias = (t.get("alias") or t.get("name")).upper()
            targets.append((alias, t.get("name").upper()))
            referenced.add(t.get("name").upper())

    # ── Step 2: Transitively chase FK parent tables ──
    # If table A has FK → table B, and B is not yet in targets, add B.
    # Repeat until no new tables are discovered.
    antijoin_null_cols, _ = find_unfiltered_fk_antijoin_null_cols(schema, ast, targets)
    added = True
    while added:
        added = False
        new_targets = []
        for alias, table_name in targets:
            resolved = schema.find_table(table_name)
            if not resolved:
                continue
            for fk in schema.tables[resolved].foreign_keys:
                if col_key(alias, fk.column_name) in antijoin_null_cols:
                    continue
                parent = fk.reference_table.upper()
                if parent not in referenced and not (omit_aliases and parent in omit_aliases):
                    new_targets.append((parent, parent))
                    referenced.add(parent)
                    added = True
        targets.extend(new_targets)

    # ── Step 3: Build the alias → table mapping & table counts ──
    alias_to_table: Dict[str, str] = {}
    table_counts: Dict[str, int] = {}
    for alias, table_name in targets:
        alias_to_table[alias] = table_name
        table_counts[table_name] = table_counts.get(table_name, 0) + 1

    def _resolve_alias(t: str, c: str) -> str:
        if t:
            return t
        for a, t_name in targets:
            st = schema.find_table(t_name)
            if st and schema.find_column(st, c):
                return a
        return t

    # Collect columns explicitly constrained to IS NULL in WHERE/HAVING so anti-join
    # LEFT JOINs (`LEFT JOIN R ON L.k = R.k WHERE R.k IS NULL`) and unfiltered FK
    # NOT EXISTS anti-joins do not unify `R.k` with inner-joined or parent PK columns.
    null_constrained_keys = set(antijoin_null_cols)
    for wl in parsed_query.get("where_literals", []):
        if wl.get("value") == "NULL" and wl.get("operator", "EQ").upper() in ("IS", "EQ", "IS NULL"):
            wt = _resolve_alias(wl.get("table", ""), wl.get("column", ""))
            if wt and wl.get("column"):
                null_constrained_keys.add(col_key(wt, wl["column"]))

    outer_on_pair_keys = set()
    for join in parsed_query.get("joins", []):
        j_type = (join.get("type") or "INNER").upper()
        if any(outer_kw in j_type for outer_kw in ("LEFT", "RIGHT", "FULL")):
            for pair in join.get("on_pairs", []):
                lt = _resolve_alias(pair["left"]["table"], pair["left"]["column"])
                rt = _resolve_alias(pair["right"]["table"], pair["right"]["column"])
                lk = col_key(lt, pair["left"]["column"])
                rk = col_key(rt, pair["right"]["column"])
                outer_on_pair_keys.add((lk, rk))
                outer_on_pair_keys.add((rk, lk))

    non_null_keys = set()
    for alias, table_name in targets:
        resolved = schema.find_table(table_name)
        if resolved:
            t_obj = schema.tables[resolved]
            pk_cols = [c for c in t_obj.columns if c.is_primary_key]
            for c in t_obj.columns:
                if getattr(c, "explicit_not_null", False) or (c.is_primary_key and len(pk_cols) == 1):
                    non_null_keys.add(col_key(alias, c.name))
    for pair in parsed_query.get("where_joins", []):
        lt = _resolve_alias(pair["left"]["table"], pair["left"]["column"])
        rt = _resolve_alias(pair["right"]["table"], pair["right"]["column"])
        lk = col_key(lt, pair["left"]["column"])
        rk = col_key(rt, pair["right"]["column"])
        if lk in antijoin_null_cols or rk in antijoin_null_cols:
            continue
        if (lk, rk) not in outer_on_pair_keys:
            non_null_keys.add(lk)
            non_null_keys.add(rk)
    for join in parsed_query.get("joins", []):
        j_type = (join.get("type") or "INNER").upper()
        if not any(outer_kw in j_type for outer_kw in ("LEFT", "RIGHT", "FULL")):
            for pair in join.get("on_pairs", []):
                lt = _resolve_alias(pair["left"]["table"], pair["left"]["column"])
                rt = _resolve_alias(pair["right"]["table"], pair["right"]["column"])
                non_null_keys.add(col_key(lt, pair["left"]["column"]))
                non_null_keys.add(col_key(rt, pair["right"]["column"]))

    # ── Step 4: Unify columns linked by explicit JOIN ON clauses, NATURAL JOINs, and USING joins ──
    for join in parsed_query.get("joins", []):
        curr_alias = (join.get("alias") or join.get("table") or "").upper()
        curr_table = alias_to_table.get(curr_alias, curr_alias)
        curr_t_obj = schema.find_table(curr_table)
        j_type = (join.get("type") or "INNER").upper()
        is_outer_join = any(outer_kw in j_type for outer_kw in ("LEFT", "RIGHT", "FULL"))

        if join.get("is_natural") and curr_t_obj:
            curr_idx = next((idx for idx, (a, _) in enumerate(targets) if a.upper() == curr_alias), -1)
            preceding = targets[:curr_idx] if curr_idx > 0 else [(a, alias_to_table.get(a, a)) for a, _ in targets if a.upper() != curr_alias]

            for prev_alias, prev_table in preceding:
                prev_t_obj = schema.find_table(prev_table)
                if not prev_t_obj:
                    continue
                for col in schema.tables[curr_t_obj].columns:
                    if schema.find_column(prev_t_obj, col.name):
                        left = col_key(prev_alias, col.name)
                        right = col_key(curr_alias, col.name)
                        equiv.union(left, right)
                        pair = {
                            "left": {"table": prev_alias, "column": col.name},
                            "right": {"table": curr_alias, "column": col.name}
                        }
                        if pair not in join.get("on_pairs", []):
                            join.setdefault("on_pairs", []).append(pair)

        elif join.get("using_cols") and curr_t_obj:
            curr_idx = next((idx for idx, (a, _) in enumerate(targets) if a.upper() == curr_alias), -1)
            preceding = targets[:curr_idx] if curr_idx > 0 else [(a, alias_to_table.get(a, a)) for a, _ in targets if a.upper() != curr_alias]
            for c_name in join["using_cols"]:
                for prev_alias, prev_table in reversed(preceding):
                    prev_t_obj = schema.find_table(prev_table)
                    if prev_t_obj and schema.find_column(prev_t_obj, c_name):
                        left = col_key(prev_alias, c_name)
                        right = col_key(curr_alias, c_name)
                        equiv.union(left, right)
                        pair = {
                            "left": {"table": prev_alias, "column": c_name},
                            "right": {"table": curr_alias, "column": c_name}
                        }
                        if pair not in join.get("on_pairs", []):
                            join.setdefault("on_pairs", []).append(pair)
                        break

        for pair in join.get("on_pairs", []):
            lt = _resolve_alias(pair["left"]["table"], pair["left"]["column"])
            rt = _resolve_alias(pair["right"]["table"], pair["right"]["column"])
            left = col_key(lt, pair["left"]["column"])
            right = col_key(rt, pair["right"]["column"])
            if is_outer_join and null_constrained_keys and non_null_keys:
                null_roots = {equiv.find(nk) for nk in null_constrained_keys}
                non_null_roots = {equiv.find(nnk) for nnk in non_null_keys}
                l_root = equiv.find(left)
                r_root = equiv.find(right)
                if (l_root in null_roots and r_root in non_null_roots) or (
                    r_root in null_roots and l_root in non_null_roots
                ):
                    continue
            equiv.union(left, right)

    # ── Step 5: Unify columns linked by implicit WHERE equality joins ──
    # e.g. WHERE a.id = b.id (no explicit JOIN keyword)
    for pair in parsed_query.get("where_joins", []):
        lt = _resolve_alias(pair["left"]["table"], pair["left"]["column"])
        rt = _resolve_alias(pair["right"]["table"], pair["right"]["column"])
        left = col_key(lt, pair["left"]["column"])
        right = col_key(rt, pair["right"]["column"])
        if left in antijoin_null_cols or right in antijoin_null_cols:
            continue
        if (left, right) in outer_on_pair_keys and null_constrained_keys and non_null_keys:
            null_roots = {equiv.find(nk) for nk in null_constrained_keys}
            non_null_roots = {equiv.find(nnk) for nnk in non_null_keys}
            l_root = equiv.find(left)
            r_root = equiv.find(right)
            if (l_root in null_roots and r_root in non_null_roots) or (
                r_root in null_roots and l_root in non_null_roots
            ):
                continue
        equiv.union(left, right)

    # ── Step 6: Unify FK column pairs from the DDL schema ──
    # e.g. orders.customer_id FK → customers.id → same equivalence class.
    # When a table declares multiple foreign keys referencing the same parent column
    # (e.g. edge/relationship tables like connected(atom_id, atom_id2) -> atom(atom_id)),
    # unify at most one FK column with the parent column so distinct sibling FK columns
    # of the same table are not falsely equated into self-loops.
    literal_constrained_cols = set()
    for wl in parsed_query.get("where_literals", []):
        if wl.get("column"):
            wt = _resolve_alias(wl.get("table", ""), wl["column"])
            literal_constrained_cols.add(col_key(wt, wl["column"]))
            literal_constrained_cols.add(("", wl["column"].upper()))

    query_referenced_cols = set(literal_constrained_cols)
    for gb in parsed_query.get("group_by", []):
        if gb.get("column"):
            gt = _resolve_alias(gb.get("table", ""), gb["column"])
            query_referenced_cols.add(col_key(gt, gb["column"]))
            query_referenced_cols.add(("", gb["column"].upper()))
    strict_ineq_pairs = set()
    if ast:
        for col_node in ast.find_all(exp.Column):
            if col_node.name:
                ct = _resolve_alias(col_node.table or "", col_node.name)
                query_referenced_cols.add(col_key(ct, col_node.name))
                query_referenced_cols.add(("", col_node.name.upper()))
        for comp in ast.find_all((exp.NEQ, exp.LT, exp.GT)):
            if isinstance(comp.left, exp.Column) and isinstance(comp.right, exp.Column):
                curr_p = comp
                in_neg = False
                not_cnt = 0
                while curr_p.parent:
                    if isinstance(curr_p.parent, exp.Not):
                        not_cnt += 1
                    if (
                        isinstance(curr_p.parent, exp.Exists)
                        and curr_p.parent.parent
                        and isinstance(curr_p.parent.parent, exp.Not)
                    ):
                        in_neg = True
                        break
                    curr_p = curr_p.parent
                if in_neg or (not_cnt % 2 == 1):
                    continue
                lt_a = _resolve_alias(comp.left.table or "", comp.left.name)
                rt_a = _resolve_alias(comp.right.table or "", comp.right.name)
                if lt_a and rt_a:
                    lk = col_key(lt_a, comp.left.name)
                    rk = col_key(rt_a, comp.right.name)
                    if lk != rk:
                        strict_ineq_pairs.add((lk, rk))
                        strict_ineq_pairs.add((rk, lk))

    for alias, table_name in targets:
        resolved = schema.find_table(table_name)
        if resolved:
            same_table_aliases = [a for a, t in targets if t.upper() == resolved.upper()]
            fks_sorted = sorted(
                enumerate(schema.tables[resolved].foreign_keys),
                key=lambda item: (
                    0 if (
                        col_key(alias, item[1].column_name) in literal_constrained_cols
                        or ("", item[1].column_name.upper()) in literal_constrained_cols
                    ) else (
                        1 if (
                            col_key(alias, item[1].column_name) in query_referenced_cols
                            or ("", item[1].column_name.upper()) in query_referenced_cols
                        ) else 2
                    ),
                    item[0],
                ),
            )
            for _, fk in fks_sorted:
                fk_ck = col_key(alias, fk.column_name)
                if null_constrained_keys and equiv.find(fk_ck) in {equiv.find(nk) for nk in null_constrained_keys}:
                    continue
                ref_t = schema.find_table(fk.reference_table)
                if ref_t:
                    matching_aliases = [a for a, t in targets if t.upper() == ref_t.upper()]
                    ref_ck = None
                    if len(matching_aliases) == 1:
                        ref_ck = col_key(matching_aliases[0], fk.reference_column)
                    elif len(matching_aliases) > 1:
                        ref_roots = {equiv.find(col_key(a, fk.reference_column)) for a in matching_aliases}
                        if len(ref_roots) == 1:
                            ref_ck = col_key(matching_aliases[0], fk.reference_column)
                    if ref_ck is not None:
                        ref_root = equiv.find(ref_ck)
                        has_sibling_col_in_root = any(
                            c.name.upper() != fk.column_name.upper()
                            and equiv.find(col_key(sib_a, c.name)) == ref_root
                            for sib_a in same_table_aliases
                            for c in schema.tables[resolved].columns
                        )
                        if has_sibling_col_in_root:
                            continue
                        fk_root = equiv.find(fk_ck)
                        has_ineq_conflict = any(
                            (equiv.find(k1) == fk_root and equiv.find(k2) == ref_root)
                            or (equiv.find(k2) == fk_root and equiv.find(k1) == ref_root)
                            for k1, k2 in strict_ineq_pairs
                        )
                        if has_ineq_conflict:
                            continue
                        equiv.union(fk_ck, ref_ck)

    # ── Step 7: Unify alias ↔ base-table columns ──
    # If alias "E" refers to table "EMPLOYEES", then (E, NAME) ≡ (EMPLOYEES, NAME).
    # When a non-aggregate scalar equality subquery (EQ_SUBQUERY) on table T is correlated
    # via an equality predicate with another alias of T (e.g. `WHERE T_sub.c = T_outer.c`),
    # the scalar subquery looks up the same entity in T (functional dependency c -> PK),
    # so unify their PK and projected columns before PK-equated alias unification.
    eq_subq_aliases = {
        (join.get("alias") or join.get("table") or "").upper()
        for join in parsed_query.get("joins", [])
        if (join.get("type") or "").upper() == "EQ_SUBQUERY" and not join.get("agg_func")
    }
    for t_name, cnt in table_counts.items():
        if cnt <= 1:
            continue
        resolved = schema.find_table(t_name)
        if not resolved:
            continue
        all_aliases = [a for a, tn in targets if tn == t_name]
        if eq_subq_aliases.intersection(all_aliases):
            for idx_a, a1 in enumerate(all_aliases):
                for a2 in all_aliases[idx_a + 1 :]:
                    if a1 not in eq_subq_aliases and a2 not in eq_subq_aliases:
                        continue
                    shares_equated_col = any(
                        equiv.find(col_key(a1, c.name)) == equiv.find(col_key(a2, c.name))
                        for c in schema.tables[resolved].columns
                    )
                    if not shares_equated_col:
                        continue
                    has_conflict = any(
                        (col_key(a1, c.name), col_key(a2, c.name)) in strict_ineq_pairs
                        or (
                            col_key(a1, c.name) in literal_constrained_cols
                            and col_key(a2, c.name) in literal_constrained_cols
                        )
                        for c in schema.tables[resolved].columns
                    )
                    if not has_conflict:
                        for c in schema.tables[resolved].columns:
                            equiv.union(col_key(a1, c.name), col_key(a2, c.name))

        if ast:
            alias_to_sel: Dict[str, exp.Select] = {}
            for t_node in ast.find_all(exp.Table):
                if t_node.name and t_node.name.upper() == t_name:
                    eff_a = (t_node.alias or t_node.name).upper()
                    enc_s = t_node.find_ancestor(exp.Select)
                    if eff_a in all_aliases and enc_s is not None:
                        alias_to_sel[eff_a] = enc_s
            grouped_alias_cols: Dict[str, Set[str]] = {}
            ungrouped_count_aliases: Set[str] = set()
            for a in all_aliases:
                sel_a = alias_to_sel.get(a)
                if not sel_a:
                    continue
                grp_a = sel_a.args.get("group")
                if grp_a:
                    g_cols = {
                        c.name.upper()
                        for c in grp_a.find_all(exp.Column)
                        if c.name and schema.find_column(resolved, c.name)
                        and (not c.table or c.table.upper() in (a, t_name))
                    }
                    if g_cols:
                        grouped_alias_cols[a] = g_cols
                elif (
                    not sel_a.find(exp.Window)
                    and any(
                        isinstance(ag, exp.Count) and ag.find_ancestor(exp.Select) is sel_a
                        for ag in sel_a.find_all(exp.Count)
                    )
                ):
                    ungrouped_count_aliases.add(a)
            if grouped_alias_cols and ungrouped_count_aliases:
                for a_grp, g_cols in grouped_alias_cols.items():
                    for a_cnt in ungrouped_count_aliases:
                        for gc in g_cols:
                            k1 = col_key(a_grp, gc)
                            k2 = col_key(a_cnt, gc)
                            if (k1, k2) in strict_ineq_pairs:
                                continue
                            if k1 in literal_constrained_cols and k2 in literal_constrained_cols:
                                continue
                            equiv.union(k1, k2)

        pk_cols = [c for c in schema.tables[resolved].columns if c.is_primary_key]
        if not pk_cols:
            if ast and not any(c.is_unique for c in schema.tables[resolved].columns):
                cte_map_by_name: Dict[str, exp.CTE] = {
                    (cte.alias or "").upper(): cte
                    for cte in ast.find_all(exp.CTE)
                    if cte.alias
                }

                def _get_direct_child_containers(sel_node: exp.Select) -> List[exp.Expression]:
                    containers: List[exp.Expression] = []
                    for t_node in sel_node.find_all(exp.Table):
                        if (
                            t_node.find_ancestor(exp.Select) is sel_node
                            and t_node.find_ancestor((exp.Where, exp.Having)) is None
                            and (t_node.name or "").upper() in cte_map_by_name
                        ):
                            containers.append(cte_map_by_name[(t_node.name or "").upper()])
                    for sq_node in sel_node.find_all(exp.Subquery):
                        if (
                            isinstance(sq_node.parent, (exp.From, exp.Join))
                            and sq_node.find_ancestor(exp.Select) is sel_node
                        ):
                            containers.append(sq_node)
                    return containers

                def _is_direct_post_agg_lookup(sel_parent: Optional[exp.Select], a_parent: str, sel_child: Optional[exp.Select]) -> bool:
                    if not sel_parent or not sel_child or sel_parent is sel_child:
                        return False
                    if not sel_child.args.get("group") and any(
                        ag.find_ancestor(exp.Select) is sel_parent
                        for ag in sel_parent.find_all(exp.AggFunc)
                    ):
                        return False
                    p_where = sel_parent.args.get("where")
                    if p_where is not None:
                        cte_ref_aliases: Set[str] = set()
                        for t_n in sel_parent.find_all(exp.Table):
                            if t_n.find_ancestor(exp.Select) is sel_parent and (t_n.name or "").upper() in cte_map_by_name:
                                cte_ref_aliases.add((t_n.alias or t_n.name or "").upper())
                                cte_ref_aliases.add((t_n.name or "").upper())
                        for sq_n in sel_parent.find_all(exp.Subquery):
                            if isinstance(sq_n.parent, (exp.From, exp.Join)) and sq_n.find_ancestor(exp.Select) is sel_parent and sq_n.alias:
                                cte_ref_aliases.add(sq_n.alias.upper())
                        for w_col in p_where.find_all(exp.Column):
                            wt = (w_col.table or "").upper()
                            if not wt or wt == a_parent.upper() or wt == t_name.upper() or wt in cte_ref_aliases:
                                return False
                    if any(col_key(a_parent, c.name) in literal_constrained_cols for c in schema.tables[resolved].columns):
                        return False
                    child_containers = _get_direct_child_containers(sel_parent)
                    return any(
                        sel_child is cont or sel_child in list(cont.find_all(exp.Select))
                        for cont in child_containers
                    )

                def _is_unfiltered_cte_join_pair(sel1: Optional[exp.Select], a1: str, sel2: Optional[exp.Select], a2: str) -> bool:
                    if not sel1 or not sel2 or sel1 is sel2:
                        return False
                    a1_has_lit = any(col_key(a1, c.name) in literal_constrained_cols for c in schema.tables[resolved].columns)
                    a2_has_lit = any(col_key(a2, c.name) in literal_constrained_cols for c in schema.tables[resolved].columns)
                    if a1_has_lit and a2_has_lit:
                        return False
                    for sel_join in ast.find_all(exp.Select):
                        if (
                            sel_join.args.get("where") is not None
                            or sel_join.args.get("group") is not None
                            or sel_join.args.get("having") is not None
                            or any(ag.find_ancestor(exp.Select) is sel_join for ag in sel_join.find_all(exp.AggFunc))
                        ):
                            continue
                        containers = _get_direct_child_containers(sel_join)
                        has_1 = any(
                            sel1 is (c.this if isinstance(c.this, exp.Select) else None)
                            and not c.this.args.get("with_")
                            for c in containers
                        )
                        has_2 = any(
                            sel2 is (c.this if isinstance(c.this, exp.Select) else None)
                            and not c.this.args.get("with_")
                            for c in containers
                        )
                        if has_1 and has_2:
                            return True
                    return False

                changed_keyless = True
                while changed_keyless:
                    changed_keyless = False
                    for idx_a, a1 in enumerate(all_aliases):
                        for a2 in all_aliases[idx_a + 1 :]:
                            sel1 = alias_to_sel.get(a1)
                            sel2 = alias_to_sel.get(a2)
                            if sel1 is sel2:
                                continue
                            if not (
                                _is_direct_post_agg_lookup(sel1, a1, sel2)
                                or _is_direct_post_agg_lookup(sel2, a2, sel1)
                                or _is_unfiltered_cte_join_pair(sel1, a1, sel2, a2)
                            ):
                                continue
                            if not any(
                                equiv.find(col_key(a1, c.name)) == equiv.find(col_key(a2, c.name))
                                for c in schema.tables[resolved].columns
                            ):
                                continue
                            if any(
                                (col_key(a1, c.name), col_key(a2, c.name)) in strict_ineq_pairs
                                for c in schema.tables[resolved].columns
                            ):
                                continue
                            for c in schema.tables[resolved].columns:
                                k1 = col_key(a1, c.name)
                                k2 = col_key(a2, c.name)
                                r1 = equiv.find(k1)
                                r2 = equiv.find(k2)
                                if r1 == r2:
                                    continue
                                if (k1, k2) in strict_ineq_pairs:
                                    continue
                                if k1 in literal_constrained_cols and k2 in literal_constrained_cols:
                                    continue
                                r1_has_lit = any(equiv.find(lk) == r1 for lk in literal_constrained_cols if lk[0])
                                r2_has_lit = any(equiv.find(lk) == r2 for lk in literal_constrained_cols if lk[0])
                                if r1_has_lit and r2_has_lit:
                                    continue
                                has_root_ineq = any(
                                    (equiv.find(x1) == r1 and equiv.find(x2) == r2)
                                    or (equiv.find(x1) == r2 and equiv.find(x2) == r1)
                                    for x1, x2 in strict_ineq_pairs
                                )
                                if has_root_ineq:
                                    continue
                                equiv.union(k1, k2)
                                changed_keyless = True
            continue

        for idx_a, a1 in enumerate(all_aliases):
            for a2 in all_aliases[idx_a + 1 :]:
                if all(
                    equiv.find(col_key(a1, pk.name)) == equiv.find(col_key(a2, pk.name))
                    for pk in pk_cols
                ):
                    for c in schema.tables[resolved].columns:
                        if c.is_primary_key:
                            continue
                        k1 = col_key(a1, c.name)
                        k2 = col_key(a2, c.name)
                        if (k1, k2) in strict_ineq_pairs:
                            continue
                        if k1 in literal_constrained_cols and k2 in literal_constrained_cols:
                            continue
                        equiv.union(k1, k2)

    for alias, t_name in targets:
        resolved = schema.find_table(t_name)
        if resolved:
            if table_counts.get(t_name, 0) == 1:
                for c in schema.tables[resolved].columns:
                    equiv.union(col_key(alias, c.name), col_key(resolved, c.name))
            else:
                all_aliases = [a for a, tn in targets if tn == t_name]
                for c in schema.tables[resolved].columns:
                    roots = {equiv.find(col_key(a, c.name)) for a in all_aliases}
                    if len(roots) == 1:
                        equiv.union(col_key(alias, c.name), col_key(resolved, c.name))

    # ── Step 8: Set operations — unify positional projection columns ──
    # In UNION/INTERSECT/EXCEPT, the i-th column of the left SELECT is
    # positionally aligned with the i-th column of the right SELECT.
    ast = parsed_query.get("ast")
    if ast:
        for set_op in ast.find_all((exp.Union, exp.Intersect, exp.Except)):
            left_sel = set_op.this if isinstance(set_op.this, exp.Select) else (set_op.this.find(exp.Select) if hasattr(set_op.this, 'find') else None)
            right_sel = set_op.expression if isinstance(set_op.expression, exp.Select) else (set_op.expression.find(exp.Select) if hasattr(set_op.expression, 'find') else None)
            if left_sel and right_sel and hasattr(left_sel, "selects") and hasattr(right_sel, "selects"):
                for l_expr, r_expr in zip(left_sel.selects, right_sel.selects):
                    l_col = l_expr.find(exp.Column)
                    r_col = r_expr.find(exp.Column)
                    if l_col and r_col:
                        left_t = l_col.table or (left_sel.find(exp.Table).alias_or_name if left_sel.find(exp.Table) else "")
                        right_t = r_col.table or (right_sel.find(exp.Table).alias_or_name if right_sel.find(exp.Table) else "")
                        equiv.union(col_key(left_t, l_col.name), col_key(right_t, r_col.name))

    if not alias_to_table:
        for t_name in schema.tables:
            alias_to_table[t_name] = t_name

    # ── Step 9: Pre-compute SymbolTable for O(1) column lookups ──
    symbol_table = SymbolTable(alias_to_table)
    for alias, t_name in targets:
        resolved = schema.find_table(t_name)
        if resolved:
            for c in schema.tables[resolved].columns:
                symbol_table.put(col_key(alias, c.name), (resolved, c.name))
                symbol_table.put(col_key(resolved, c.name), (resolved, c.name))

    equiv.symbol_table = symbol_table

    return equiv, targets, alias_to_table
