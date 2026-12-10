#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

# Load optional local settings without printing credentials.
if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

export EFFI_PG_HOST="${EFFI_PG_HOST:-127.0.0.1}"
export EFFI_PG_PORT="${EFFI_PG_PORT:-7001}"
export EFFI_PG_USER="${EFFI_PG_USER:-root}"
export EFFI_PG_PASSWORD="${EFFI_PG_PASSWORD:-123456}"
export EFFI_PG_DOCKER_CONTAINER="${EFFI_PG_DOCKER_CONTAINER:-postgresql_small}"
export PORT="${PORT:-8000}"

if [[ ! -x "$ROOT_DIR/venv/bin/python" ]]; then
  echo "Python environment missing; setting it up..."
  "$ROOT_DIR/setup_env.sh"
fi

PYTHON="$ROOT_DIR/venv/bin/python"

if command -v docker >/dev/null 2>&1 && docker inspect "$EFFI_PG_DOCKER_CONTAINER" >/dev/null 2>&1; then
  DB_RUNNING="$(docker inspect --format '{{.State.Running}}' "$EFFI_PG_DOCKER_CONTAINER")"
  if [[ "$DB_RUNNING" != "true" ]]; then
    echo "Starting PostgreSQL benchmark container: $EFFI_PG_DOCKER_CONTAINER"
    docker start "$EFFI_PG_DOCKER_CONTAINER" >/dev/null
  fi
fi

echo "Waiting for University and Effi-SQL PostgreSQL databases at $EFFI_PG_HOST:$EFFI_PG_PORT..."
DB_READY=0
for attempt in $(seq 1 60); do
  if "$PYTHON" - <<'PY' >/dev/null 2>&1
import os
import psycopg2

host = os.environ["EFFI_PG_HOST"]
port = int(os.environ["EFFI_PG_PORT"])
user = os.environ["EFFI_PG_USER"]
password = os.environ["EFFI_PG_PASSWORD"]
for database in ("university", "polar_equipment", "solar_panel", "robot_fault_prediction"):
    with psycopg2.connect(
        host=host, port=port, user=user, password=password,
        dbname=database, connect_timeout=2,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
PY
  then
    DB_READY=1
    break
  fi
  sleep 1
done

if [[ "$DB_READY" != "1" ]]; then
  echo "PostgreSQL is not ready or one of the four benchmark databases is missing." >&2
  echo "Check EFFI_PG_HOST, EFFI_PG_PORT, EFFI_PG_USER, and EFFI_PG_PASSWORD." >&2
  echo "Expected databases: university, polar_equipment, solar_panel, robot_fault_prediction." >&2
  exit 1
fi

echo "All benchmark databases are ready. Starting LASSO web server on port $PORT..."
export PYTHONPATH="$ROOT_DIR:$ROOT_DIR/src:$ROOT_DIR/sql-execution-tester:$ROOT_DIR/web${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" "$ROOT_DIR/web/server.py"
