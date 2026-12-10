from __future__ import annotations

import atexit
import functools
import glob
import hashlib
import json
import logging
import os
import random
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

try:
    import pysqlite3 as sqlite3
except ImportError:
    import sqlite3

import sqlglot
from sqlglot import exp

try:
    import psycopg2
except ImportError:
    psycopg2 = None

try:
    from py_pglite.config import PGliteConfig
except ImportError:
    PGliteConfig = None

try:
    import pymysql
except ImportError:
    pymysql = None

logger = logging.getLogger(__name__)

_PGLITE_ENV_DIR = Path(__file__).resolve().parent / ".pglite_env"
_PGLITE_RUNNER_JS = """
const { PGlite } = require('@electric-sql/pglite');
const { PGLiteSocketServer } = require('@electric-sql/pglite-socket');
const fs = require('fs');

const SOCKET_PATH = process.env.PGLITE_SOCKET_PATH;
if (SOCKET_PATH && fs.existsSync(SOCKET_PATH)) {
  try { fs.unlinkSync(SOCKET_PATH); } catch (_) {}
}

async function start() {
  const db = new PGlite();
  await db.waitReady;
  const server = new PGLiteSocketServer({ db, path: SOCKET_PATH });
  await server.start();
  const shutdown = async () => {
    try { await server.stop(); } catch (_) {}
    try { await db.close(); } catch (_) {}
    process.exit(0);
  };
  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}

start().catch((err) => {
  console.error(err);
  process.exit(1);
});
""".strip()


@functools.lru_cache(maxsize=128)
def _make_postgres_fk_deferrable(schema_sql: str) -> str:
    """
    Transforms PostgreSQL DDL so foreign keys are DEFERRABLE INITIALLY DEFERRED.
    This allows datasets to be loaded in any order inside a transaction and validated
    via SET CONSTRAINTS ALL IMMEDIATE without table-ordering issues.
    """
    if not schema_sql or not schema_sql.strip():
        return schema_sql
    try:
        parsed = [s for s in sqlglot.parse(schema_sql, read="postgres") if s is not None]
        modified = False
        for stmt in parsed:
            for ref in stmt.find_all(exp.Reference):
                opts = list(ref.args.get("options") or [])
                if not any("DEFERRABLE" in str(o).upper() for o in opts):
                    opts.extend(["DEFERRABLE", "INITIALLY DEFERRED"])
                    ref.set("options", opts)
                    modified = True
        if modified:
            return ";\n".join(s.sql("postgres") for s in parsed) + ";"
    except Exception:
        pass

    return re.sub(
        r'(\bREFERENCES\s+["`\w]+(?:\s*\([^)]+\))?(?:\s+ON\s+(?:DELETE|UPDATE)\s+[A-Za-z\s]+)*)(?!\s*DEFERRABLE)',
        r"\1 DEFERRABLE INITIALLY DEFERRED",
        schema_sql,
        flags=re.IGNORECASE,
    )


def _find_binary(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    nvm_candidates = sorted(
        glob.glob(os.path.expanduser(f"~/.nvm/versions/node/*/bin/{name}")),
        reverse=True,
    )
    for candidate in nvm_candidates:
        if os.access(candidate, os.X_OK):
            return candidate
    for prefix in ("/usr/local/bin", "/usr/bin", "/opt/homebrew/bin"):
        candidate = os.path.join(prefix, name)
        if os.access(candidate, os.X_OK):
            return candidate
    return None


_NPM_INSTALL_LOCK = threading.Lock()


def _ensure_pglite_node_modules() -> Path:
    node_modules = _PGLITE_ENV_DIR / "node_modules"
    if (node_modules / "@electric-sql" / "pglite").exists():
        return node_modules

    with _NPM_INSTALL_LOCK:
        if (node_modules / "@electric-sql" / "pglite").exists():
            return node_modules
        npm_bin = _find_binary("npm")
        node_bin = _find_binary("node")
        if not npm_bin or not node_bin:
            raise RuntimeError("Node.js and npm are required for PGlite execution testing.")

        _PGLITE_ENV_DIR.mkdir(parents=True, exist_ok=True)
        pkg_json = _PGLITE_ENV_DIR / "package.json"
        if not pkg_json.exists():
            pkg_json.write_text(
                json.dumps(
                    {
                        "name": "lasso-pglite-env",
                        "version": "1.0.0",
                        "private": True,
                        "dependencies": {
                            "@electric-sql/pglite": "^0.3.0",
                            "@electric-sql/pglite-socket": "^0.0.8",
                        },
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        env = os.environ.copy()
        node_dir = str(Path(node_bin).parent)
        env["PATH"] = f"{node_dir}:{env.get('PATH', '')}"
        subprocess.run(
            [npm_bin, "install", "--no-audit", "--no-fund"],
            cwd=str(_PGLITE_ENV_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
        )
    return node_modules


class _PGliteWorker:
    """Thread-local embedded PGlite server with cached schema and transactional reset."""

    def __init__(self) -> None:
        if psycopg2 is None:
            raise RuntimeError("psycopg2 is required for postgres/PGlite execution testing.")
        if PGliteConfig is None:
            raise RuntimeError("py-pglite is required for PGlite execution testing.")

        self.pg_config = PGliteConfig(log_level="ERROR", auto_install_deps=False, node_modules_check=False)
        self.socket_path = Path(self.pg_config.socket_path)
        self.socket_dir = self.socket_path.parent
        self.runner_path = self.socket_dir / "pglite_runner.js"
        self.process: Optional[subprocess.Popen] = None
        self.conn: Any = None
        self.loaded_schema_key: Optional[str] = None

    def ensure_started(self) -> Any:
        if self.process is not None and self.process.poll() is None and self.conn is not None and not self.conn.closed:
            return self.conn

        self.shutdown()
        node_bin = _find_binary("node")
        if not node_bin:
            raise RuntimeError("Node.js binary not found; required for PGlite.")
        node_modules = _ensure_pglite_node_modules()

        self.socket_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.runner_path.write_text(_PGLITE_RUNNER_JS, encoding="utf-8")

        env = os.environ.copy()
        env["NODE_PATH"] = str(node_modules)
        env["PGLITE_SOCKET_PATH"] = str(self.socket_path)
        env["PATH"] = f"{Path(node_bin).parent}:{env.get('PATH', '')}"

        self.process = subprocess.Popen(
            [node_bin, str(self.runner_path)],
            cwd=str(self.socket_dir),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )

        deadline = time.monotonic() + self.pg_config.timeout
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                err_out = ""
                if self.process.stderr:
                    err_out = self.process.stderr.read()[:1000]
                raise RuntimeError(f"PGlite exited unexpectedly during startup: {err_out}")
            if self.socket_path.exists():
                try:
                    conn = psycopg2.connect(
                        host=str(self.socket_dir),
                        port=5432,
                        user="postgres",
                        password="postgres",
                        dbname="postgres",
                    )
                    conn.autocommit = False
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1;")
                    conn.commit()
                    self.conn = conn
                    self.loaded_schema_key = None
                    return self.conn
                except Exception as exc:
                    last_err = exc
            time.sleep(0.05)

        self.shutdown()
        raise RuntimeError(f"Timed out waiting for PGlite socket readiness: {last_err}")

    def prepare(self, schema: Optional[str], dataset: Optional[str]) -> Any:
        for attempt in range(2):
            conn = self.ensure_started()
            try:
                conn.rollback()
                schema_text = (schema or "").strip()
                schema_key = hashlib.sha256(schema_text.encode("utf-8")).hexdigest()

                if schema_key != self.loaded_schema_key:
                    with conn.cursor() as cur:
                        cur.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
                        if schema_text:
                            try:
                                schema_to_exec = _make_postgres_fk_deferrable(schema_text)
                                cur.execute(schema_to_exec)
                            except Exception as exc:
                                conn.rollback()
                                self.loaded_schema_key = None
                                raise RuntimeError(f"SCHEMA_ERROR: {exc}") from exc
                    conn.commit()
                    self.loaded_schema_key = schema_key

                dataset_text = (dataset or "").strip()
                with conn.cursor() as cur:
                    cur.execute("SELECT setseed(0.42);")
                    if dataset_text:
                        try:
                            cur.execute("SET LOCAL statement_timeout = 5000;")
                            cur.execute(dataset_text)
                            cur.execute("SET CONSTRAINTS ALL IMMEDIATE;")
                        except Exception as exc:
                            conn.rollback()
                            raise RuntimeError(f"DATASET_ERROR: {exc}") from exc
                return conn
            except (psycopg2.OperationalError, psycopg2.InterfaceError):
                self.shutdown()
                if attempt == 1:
                    raise
        raise RuntimeError("Failed to prepare PGlite instance.")

    def reset_dataset(self) -> None:
        if self.conn is not None and not self.conn.closed:
            try:
                self.conn.rollback()
            except Exception:
                self.shutdown()

    def shutdown(self) -> None:
        self.loaded_schema_key = None
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        if self.process is not None:
            try:
                if self.process.poll() is None:
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait(timeout=2)
            except Exception:
                pass
            if self.process.stderr:
                try:
                    self.process.stderr.close()
                except Exception:
                    pass
            self.process = None
        if self.socket_dir.exists():
            shutil.rmtree(self.socket_dir, ignore_errors=True)


_THREAD_LOCAL = threading.local()
_WORKERS_LOCK = threading.Lock()
_ALL_WORKERS: list[_PGliteWorker] = []


def _get_pglite_worker() -> _PGliteWorker:
    worker = getattr(_THREAD_LOCAL, "pglite_worker", None)
    if worker is None:
        worker = _PGliteWorker()
        _THREAD_LOCAL.pglite_worker = worker
        with _WORKERS_LOCK:
            _ALL_WORKERS.append(worker)
    return worker


def _shutdown_all_pglite_workers() -> None:
    with _WORKERS_LOCK:
        workers = list(_ALL_WORKERS)
        _ALL_WORKERS.clear()
    for worker in workers:
        worker.shutdown()


atexit.register(_shutdown_all_pglite_workers)


class DBConnection:
    def __init__(self, dialect: str, schema: str, dataset: str, db_config: Optional[dict] = None):
        self.dialect = "postgres" if dialect == "postgresql" else dialect
        self.schema = schema
        self.dataset = dataset
        self.db_config = db_config
        self.conn: Any = None
        self.uses_savepoints: bool = False
        self._pglite_worker: Optional[_PGliteWorker] = None
        self.rng: Optional[random.Random] = None
        self.db_name: Optional[str] = None

    def __enter__(self):
        self.conn = self.setup_db()
        return self.conn

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def close(self) -> None:
        if self._pglite_worker is not None:
            self._pglite_worker.reset_dataset()
            self.conn = None
            return

        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None

        if self.db_name and self.dialect == "mysql" and pymysql is not None:
            try:
                config = self.db_config or {}
                host = config.get("host", os.environ.get("MYSQL_HOST", "localhost"))
                port = int(config.get("port", os.environ.get("MYSQL_PORT", 33060)))
                admin_conn = pymysql.connect(
                    host=host,
                    port=port,
                    user=config.get("user", "root"),
                    password=config.get("password", "test"),
                    autocommit=True,
                )
                with admin_conn.cursor() as cursor:
                    cursor.execute(f"DROP DATABASE IF EXISTS {self.db_name};")
                admin_conn.close()
            except Exception as exc:
                logger.warning("Error dropping MySQL database %s: %s", self.db_name, exc)

    def reset_random(self) -> None:
        if self.dialect == "sqlite" and self.rng is not None:
            self.rng.seed(42)
        elif self.dialect == "postgres" and self.conn is not None and not self.uses_savepoints:
            try:
                with self.conn.cursor() as cur:
                    cur.execute("SELECT setseed(0.42);")
            except Exception:
                pass

    def setup_db(self) -> Any:
        try:
            return self._setup_db_inner()
        except Exception:
            self.close()
            raise

    def _setup_db_inner(self) -> Any:
        if self.dialect == "sqlite":
            conn = sqlite3.connect(":memory:")
            self.rng = random.Random(42)

            def mock_random():
                return self.rng.randint(-9223372036854775808, 9223372036854775807)

            def mock_randomblob(n):
                if n is None or n <= 0:
                    return b""
                return bytes([self.rng.randint(0, 255) for _ in range(n)])

            conn.create_function("RANDOM", 0, mock_random)
            conn.create_function("RANDOMBLOB", 1, mock_randomblob)

            cursor = conn.cursor()
            cursor.execute("PRAGMA foreign_keys = OFF;")

            if self.schema:
                try:
                    cursor.executescript(self.schema)
                except Exception as exc:
                    conn.close()
                    raise RuntimeError(f"SCHEMA_ERROR: {exc}") from exc

            self.conn = conn

            if self.dataset:
                try:
                    cursor.executescript(self.dataset)
                except Exception as exc:
                    raise RuntimeError(f"DATASET_ERROR: {exc}") from exc

            try:
                cursor.execute("PRAGMA foreign_keys = ON;")
                cursor.execute("PRAGMA foreign_key_check;")
                if cursor.fetchall():
                    raise RuntimeError("DATASET_ERROR: The provided dataset violated foreign key constraints.")
            except Exception as exc:
                if str(exc).startswith("DATASET_ERROR:"):
                    raise
                raise RuntimeError(f"DATASET_ERROR: Foreign key check failed: {exc}") from exc
            return conn

        if self.dialect == "postgres":
            worker = _get_pglite_worker()
            self._pglite_worker = worker
            self.uses_savepoints = True
            self.conn = worker.prepare(self.schema, self.dataset)
            return self.conn

        if self.dialect == "mysql":
            if pymysql is None:
                raise RuntimeError("pymysql is required for MySQL execution testing.")
            config = self.db_config or {}
            host = config.get("host", os.environ.get("MYSQL_HOST", "localhost"))
            port = int(config.get("port", os.environ.get("MYSQL_PORT", 33060)))
            user = config.get("user", "root")
            password = config.get("password", "test")

            admin_conn = pymysql.connect(host=host, port=port, user=user, password=password)
            admin_conn.autocommit = True

            self.db_name = f"test_db_{uuid.uuid4().hex}"
            with admin_conn.cursor() as cursor:
                cursor.execute(f"CREATE DATABASE {self.db_name};")
            admin_conn.close()

            conn = pymysql.connect(
                host=host,
                port=port,
                user=user,
                password=password,
                database=self.db_name,
                client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS,
            )
            self.conn = conn
            conn.autocommit = True
            cursor = conn.cursor()
            cursor.execute("SET FOREIGN_KEY_CHECKS = 0, sql_mode = 'ANSI_QUOTES';")

            if self.schema:
                try:
                    cursor.execute(self.schema)
                except Exception as exc:
                    raise RuntimeError(f"SCHEMA_ERROR: {exc}") from exc
            if self.dataset:
                try:
                    cursor.execute(self.dataset)
                except Exception as exc:
                    raise RuntimeError(f"DATASET_ERROR: {exc}") from exc

            cursor.execute("SET FOREIGN_KEY_CHECKS = 1;")
            fk_query = """
            SELECT
                CONSTRAINT_NAME, TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
            FROM
                information_schema.KEY_COLUMN_USAGE
            WHERE
                REFERENCED_TABLE_NAME IS NOT NULL AND TABLE_SCHEMA = DATABASE();
            """
            cursor.execute(fk_query)
            fks = cursor.fetchall()

            constraints: dict[str, dict[str, Any]] = {}
            for c_name, table, column, ref_table, ref_column in fks:
                if c_name not in constraints:
                    constraints[c_name] = {"table": table, "ref_table": ref_table, "cols": [], "ref_cols": []}
                constraints[c_name]["cols"].append(column)
                constraints[c_name]["ref_cols"].append(ref_column)

            for c_data in constraints.values():
                table = c_data["table"]
                ref_table = c_data["ref_table"]
                join_conds = " AND ".join(f"t.{c} = r.{rc}" for c, rc in zip(c_data["cols"], c_data["ref_cols"]))
                not_null_conds = " AND ".join(f"t.{c} IS NOT NULL" for c in c_data["cols"])
                check_query = f"""
                SELECT 1
                FROM {table} t
                LEFT JOIN {ref_table} r ON {join_conds}
                WHERE ({not_null_conds}) AND r.{c_data['ref_cols'][0]} IS NULL
                LIMIT 1;
                """
                cursor.execute(check_query)
                if cursor.fetchone():
                    raise RuntimeError("DATASET_ERROR: The provided dataset violated foreign key constraints.")
            return conn

        raise ValueError(f"Unsupported dialect: {self.dialect}")
