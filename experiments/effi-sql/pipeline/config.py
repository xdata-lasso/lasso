from __future__ import annotations

import os
from pathlib import Path
import sys

# .../experiments/effi-sql/pipeline/config.py -> repo root
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EFFI_DIR = REPO_ROOT / "experiments" / "effi-sql"
DATA_PATH = EFFI_DIR / "effi-sql-pg.json"
CACHE_DIR = EFFI_DIR / "cache"
RESULTS_DIR = EFFI_DIR / "results"

PG_HOST = os.environ.get("EFFI_PG_HOST", "127.0.0.1")
PG_PORT = int(os.environ.get("EFFI_PG_PORT", "7001"))
PG_USER = os.environ.get("EFFI_PG_USER", "root")
PG_PASSWORD = os.environ.get("EFFI_PG_PASSWORD", "123456")
PG_DOCKER_CONTAINER = os.environ.get("EFFI_PG_DOCKER_CONTAINER", "postgresql_small")

DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_THINKING = "MEDIUM"
DEFAULT_MAX_OUTPUT_TOKENS = 16384
LASSO_SEED = 42
ROW_PREVIEW_LIMIT = 50
MAX_FEEDBACK_FAILURES = 3


def pg_config_for_db(db: str) -> dict:
    return {
        "host": PG_HOST,
        "port": PG_PORT,
        "user": PG_USER,
        "password": PG_PASSWORD,
        "dbname": db,
    }
