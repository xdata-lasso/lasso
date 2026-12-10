from __future__ import annotations

import os
from pathlib import Path
import subprocess

from .config import (
    CACHE_DIR,
    PG_DOCKER_CONTAINER,
    PG_HOST,
    PG_PASSWORD,
    PG_PORT,
    PG_USER,
)
from lasso_api import consolidate_ddl, parse_ddl_to_schema


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _validate_lasso_ddl(ddl: str, db: str) -> None:
    try:
        schema = parse_ddl_to_schema(ddl)
    except Exception as exc:
        raise RuntimeError(f"Could not parse consolidated Lasso DDL for {db}: {exc}") from exc
    if not getattr(schema, "tables", None):
        raise RuntimeError(f"Consolidated Lasso DDL for {db} contains no tables")


def _run_pg_dump(db: str) -> str:
    env = dict(os.environ)
    env["PGPASSWORD"] = PG_PASSWORD

    proc = None
    if PG_DOCKER_CONTAINER:
        docker_cmd = [
            "docker",
            "exec",
            "-e",
            f"PGPASSWORD={PG_PASSWORD}",
            PG_DOCKER_CONTAINER,
            "pg_dump",
            "-U",
            PG_USER,
            "--schema-only",
            "--no-owner",
            "--no-privileges",
            db,
        ]
        try:
            proc = subprocess.run(docker_cmd, capture_output=True, text=True, timeout=180)
        except Exception:
            proc = None

    if proc is None or proc.returncode != 0:
        host_cmd = [
            "pg_dump",
            "-h",
            PG_HOST,
            "-p",
            str(PG_PORT),
            "-U",
            PG_USER,
            "--schema-only",
            "--no-owner",
            "--no-privileges",
            db,
        ]
        host_proc = subprocess.run(host_cmd, capture_output=True, text=True, env=env, timeout=180)
        if host_proc.returncode != 0:
            detail = host_proc.stderr.strip()
            if proc is not None and proc.stderr:
                detail = f"{proc.stderr.strip()}\n--- host fallback ---\n{detail}"
            raise RuntimeError(f"pg_dump failed for {db}: {detail[:1500]}")
        proc = host_proc

    return proc.stdout


def dump_schema(db: str, refresh: bool = False) -> tuple[str, str]:
    """
    Return ``(real_ddl, lasso_ddl)`` for a database, cached on disk.

    New dumps consolidate all ``ALTER TABLE ... ADD CONSTRAINT`` clauses directly
    into self-contained ``CREATE TABLE`` statements via ``consolidate_ddl``.
    Existing cached ``.real.sql`` files are preserved unless ``refresh=True`` so
    existing prompt caches remain valid, while ``lasso_ddl`` is always normalized.
    """
    real_path = CACHE_DIR / "ddl" / f"{db}.real.sql"
    lasso_path = CACHE_DIR / "ddl" / f"{db}.lasso.sql"

    if not refresh and real_path.exists():
        real_ddl = real_path.read_text(encoding="utf-8")
        if lasso_path.exists():
            cached_lasso = lasso_path.read_text(encoding="utf-8")
            if "without time zone" not in cached_lasso.lower():
                return real_ddl, cached_lasso
        lasso_ddl = consolidate_ddl(
            real_ddl, dialect="postgres", for_lasso=True, include_foreign_keys=False
        )
        _validate_lasso_ddl(lasso_ddl, db)
        _write_atomic(lasso_path, lasso_ddl)
        return real_ddl, lasso_ddl

    raw_dump = _run_pg_dump(db)
    real_ddl = consolidate_ddl(raw_dump, dialect="postgres", for_lasso=False)
    lasso_ddl = consolidate_ddl(
        raw_dump, dialect="postgres", for_lasso=True, include_foreign_keys=False
    )
    _validate_lasso_ddl(lasso_ddl, db)
    _write_atomic(real_path, real_ddl)
    _write_atomic(lasso_path, lasso_ddl)
    return real_ddl, lasso_ddl
