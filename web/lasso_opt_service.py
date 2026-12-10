"""
LASSO-Opt Live Streaming Service for Web Demo
=============================================
Connects the browser LASSO-Opt tab to the real backend pipeline:
  - PostgreSQL benchmark databases used for final query results and warm timing
  - LASSO 1-way + lazy 2-way adversarial dataset synthesis & execution testing
  - Gemini LLM optimization & Counterexample-Guided Inductive Synthesis (CEGIS) repair
  - Fine-grained Server-Sent Events (SSE) streaming of every workflow step
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
EFFI_DIR = REPO_ROOT / "experiments" / "effi-sql"
SRC_DIR = REPO_ROOT / "src"
TESTER_DIR = REPO_ROOT / "sql-execution-tester"

for _p in (str(REPO_ROOT), str(EFFI_DIR), str(SRC_DIR), str(TESTER_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import psycopg2  # noqa: E402
import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from db_connection import DBConnection  # noqa: E402
from lasso_api import (  # noqa: E402
    Dataset,
    consolidate_ddl,
    dequote_sql,
    execution_test,
    generate_datasets,
    has_schema_tables,
    merge_datasets,
    normalize_sql,
)
from pipeline.config import (  # noqa: E402
    CACHE_DIR as EFFI_CACHE_DIR,
    DATA_PATH as EFFI_DATA_PATH,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_THINKING,
    LASSO_SEED,
    MAX_FEEDBACK_FAILURES,
    ROW_PREVIEW_LIMIT,
    pg_config_for_db,
)
from pipeline.ddl import dump_schema  # noqa: E402
from pipeline.llm import GeminiClient, LLMCache  # noqa: E402
from pipeline.prompts import (  # noqa: E402
    build_initial_prompt,
    build_repair_prompt,
    extract_sql,
    format_lasso_feedback,
    format_plan,
    format_static_feedback,
)
from pipeline.verify import time_queries  # noqa: E402

LIVE_PG_DATABASES = [
    {
        "id": "university",
        "label": "university (XData Benchmark · PostgreSQL 16)",
        "dialect": "postgres",
        "live_pg": True,
    },
    *[
        {
            "id": database_id,
            "label": f"{database_id} (Effi-SQL replay; live PostgreSQL)",
            "dialect": "postgres",
            "live_pg": True,
        }
        for database_id in ("polar_equipment", "solar_panel", "robot_fault_prediction")
    ],
]

# Recorded repair examples from the Effi-SQL x LASSO experiment.
# Candidate SQL is replayed; this demo runs verification and timing at request time.
EFFI_REPLAY_BADGE = "Recorded response sequence · Runtime LASSO checks"
EFFI_REPLAY_STORY = (
    "Replays saved candidates and runs LASSO checks; the displayed results come from this server's current run."
)
UNIVERSITY_REPLAY_BADGE = "Offline preset · Saved SQL candidates · Runtime LASSO checks"
UNIVERSITY_REPLAY_STORY = (
    "Replays saved SQL candidates and attempts LASSO checks. PostgreSQL timing requires a verified rewrite and an available database."
)

EFFI_SHOWCASE_META: List[Dict[str, Any]] = [
    {
        "effi_id": "282",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#282 (polar_equipment): Relational Division EXISTS + Scalar Subquery",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "248",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#248 (polar_equipment): Redundant CTE Semi-Join Elimination Trap",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "283",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#283 (polar_equipment): Multi-Join Projection & Equi-Join Key Trap",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "250",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#250 (solar_panel): DISTINCT Subquery Join + 3VL NOT IN ('DELETE') Trap",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "265",
        "category": "effi_sql",
        "badge": "Recorded multi-round sequence · Runtime LASSO checks",
        "title": "#265 (robot_fault_prediction): Anti-Join Nullable Foreign-Key Trap",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "258",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#258 (solar_panel): 7-Way FULL JOIN Pivot -> Single-Pass FILTER Aggregate",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "290",
        "category": "effi_sql",
        "badge": "Recorded multi-round sequence · Runtime LASSO checks",
        "title": "#290 (polar_equipment): Top-5 Ranked Groups Tie-Preserving Rewrite",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "252",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#252 (robot_fault_prediction): Window array_agg() OVER (...) Repair",
        "story": EFFI_REPLAY_STORY,
    },
    {
        "effi_id": "236",
        "category": "effi_sql",
        "badge": EFFI_REPLAY_BADGE,
        "title": "#236 (solar_panel): Row-Order & Mixed-NULL Tie Verification",
        "story": EFFI_REPLAY_STORY,
    },
]

UNIVERSITY_PRESETS: List[Dict[str, Any]] = [
    {
        "key": "university_dept_takes_null_trap",
        "effi_id": None,
        "category": "university",
        "badge": UNIVERSITY_REPLAY_BADGE,
        "title": "High-Budget Departments Grade-A Enrollments & Staffing",
        "story": UNIVERSITY_REPLAY_STORY,
        "db": "university",
        "difficulty": "medium",
        "base_sql": (
            "SELECT\n"
            "  d.dept_name,\n"
            "  d.building,\n"
            "  (SELECT COUNT(*) FROM takes t JOIN course c ON c.course_id = t.course_id WHERE c.dept_name = d.dept_name AND t.grade = 'A') AS a_enrollments,\n"
            "  (SELECT COUNT(*) FROM instructor i WHERE i.dept_name = d.dept_name AND i.salary >= 70000) AS senior_instructors\n"
            "FROM department d\n"
            "WHERE d.budget >= 85000\n"
            "  AND d.dept_name NOT IN (\n"
            "    SELECT c2.dept_name FROM course c2 WHERE c2.credits > 4\n"
            "  )\n"
            "ORDER BY d.dept_name;"
        ),
        "human_gold_sql": "",
        "offline_replay": True,
    },
    {
        "key": "university_course_gpa_and_prereqs",
        "effi_id": None,
        "category": "university",
        "badge": UNIVERSITY_REPLAY_BADGE,
        "title": "Prerequisite Courses Grade-A Count & Avg GPA",
        "story": UNIVERSITY_REPLAY_STORY,
        "db": "university",
        "difficulty": "hard",
        "base_sql": (
            "SELECT\n"
            "  c.course_id,\n"
            "  c.title,\n"
            "  c.dept_name,\n"
            "  (SELECT COUNT(*) FROM takes t WHERE t.course_id = c.course_id AND t.grade = 'A') AS a_count,\n"
            "  (SELECT AVG(gv.value)\n"
            "   FROM takes t2\n"
            "   JOIN grade_value gv ON gv.grade = t2.grade\n"
            "   WHERE t2.course_id = c.course_id) AS avg_gpa\n"
            "FROM course c\n"
            "WHERE c.credits >= 4\n"
            "  AND c.title <= 'Course Title 0800'\n"
            "  AND c.course_id IN (SELECT p.course_id FROM prereq p)\n"
            "  AND c.dept_name NOT IN (SELECT d.dept_name FROM department d WHERE d.budget < 60000)\n"
            "ORDER BY c.course_id;"
        ),
        "human_gold_sql": "",
        "offline_replay": True,
    },
    {
        "key": "university_course_takes_subqueries",
        "effi_id": None,
        "category": "university",
        "badge": UNIVERSITY_REPLAY_BADGE,
        "title": "High-Credit Courses & Grade-A Enrollment Counts",
        "story": UNIVERSITY_REPLAY_STORY,
        "db": "university",
        "difficulty": "hard",
        "base_sql": (
            "SELECT\n"
            "  c.course_id,\n"
            "  c.title,\n"
            "  c.dept_name,\n"
            "  (SELECT COUNT(*) FROM takes t WHERE t.course_id = c.course_id AND t.grade = 'A') AS a_count,\n"
            "  (SELECT COUNT(*) FROM takes t2 WHERE t2.course_id = c.course_id) AS total_enrolled\n"
            "FROM course c\n"
            "WHERE c.credits >= 4\n"
            "  AND c.title <= 'Course Title 0800'\n"
            "  AND c.course_id NOT IN (\n"
            "    SELECT t3.course_id FROM takes t3 WHERE t3.grade IS NULL AND t3.year = 2023 AND t3.semester = 'Fall'\n"
            "  )\n"
            "  AND c.dept_name NOT IN (\n"
            "    SELECT d.dept_name FROM department d WHERE d.budget < 50000\n"
            "  )\n"
            "ORDER BY c.course_id;"
        ),
        "human_gold_sql": "",
        "offline_replay": True,
    },
    {
        "key": "university_student_takes_multi_trap",
        "effi_id": None,
        "category": "university",
        "badge": UNIVERSITY_REPLAY_BADGE,
        "title": "Senior Students Grade-A Course Load",
        "story": UNIVERSITY_REPLAY_STORY,
        "db": "university",
        "difficulty": "hard",
        "base_sql": (
            "SELECT\n"
            "  s.id,\n"
            "  s.name,\n"
            "  s.dept_name,\n"
            "  (SELECT COUNT(*) FROM takes t WHERE t.id = s.id AND t.grade = 'A') AS a_grades,\n"
            "  (SELECT COUNT(*) FROM takes t2 WHERE t2.id = s.id) AS total_taken\n"
            "FROM student s\n"
            "WHERE s.tot_cred >= 100\n"
            "  AND EXISTS (\n"
            "    SELECT 1 FROM takes t3 WHERE t3.id = s.id AND t3.year = 2023\n"
            "  )\n"
            "  AND s.dept_name NOT IN (\n"
            "    SELECT c2.dept_name FROM course c2 WHERE c2.credits > 4\n"
            "  )\n"
            "ORDER BY s.id;"
        ),
        "human_gold_sql": "",
        "offline_replay": True,
    },
]

UNIVERSITY_RECORDED_SQL: Dict[str, List[Dict[str, Any]]] = {
    "university_dept_takes_null_trap": [
        {"sql": """SELECT d.dept_name, d.building,
  COUNT(CASE WHEN t.grade = 'A' THEN 1 END) AS a_enrollments,
  COUNT(CASE WHEN i.salary >= 70000 THEN 1 END) AS senior_instructors
FROM department d
LEFT JOIN course c ON c.dept_name = d.dept_name
LEFT JOIN takes t ON t.course_id = c.course_id
LEFT JOIN instructor i ON i.dept_name = d.dept_name
WHERE d.budget >= 85000
  AND d.dept_name NOT IN (SELECT c2.dept_name FROM course c2 WHERE c2.credits > 4)
GROUP BY d.dept_name, d.building
ORDER BY d.dept_name;"""},
        {"sql": """WITH a_counts AS (
  SELECT c.dept_name, COUNT(*) AS a_enrollments
  FROM takes t JOIN course c ON c.course_id = t.course_id
  WHERE t.grade = 'A'
  GROUP BY c.dept_name
), senior_counts AS (
  SELECT dept_name, COUNT(*) AS senior_instructors
  FROM instructor WHERE salary >= 70000 GROUP BY dept_name
)
SELECT d.dept_name, d.building, COALESCE(a.a_enrollments, 0) AS a_enrollments,
  COALESCE(s.senior_instructors, 0) AS senior_instructors
FROM department d
LEFT JOIN a_counts a ON a.dept_name = d.dept_name
LEFT JOIN senior_counts s ON s.dept_name = d.dept_name
WHERE d.budget >= 85000
  AND NOT EXISTS (SELECT 1 FROM course c2 WHERE c2.dept_name = d.dept_name AND c2.credits > 4)
ORDER BY d.dept_name;"""},
        {"sql": """WITH a_counts AS (
  SELECT c.dept_name, COUNT(*) AS a_enrollments
  FROM takes t JOIN course c ON c.course_id = t.course_id
  WHERE t.grade = 'A'
  GROUP BY c.dept_name
), senior_counts AS (
  SELECT dept_name, COUNT(*) AS senior_instructors
  FROM instructor WHERE salary >= 70000 GROUP BY dept_name
)
SELECT d.dept_name, d.building, COALESCE(a.a_enrollments, 0) AS a_enrollments,
  COALESCE(s.senior_instructors, 0) AS senior_instructors
FROM department d
LEFT JOIN a_counts a ON a.dept_name = d.dept_name
LEFT JOIN senior_counts s ON s.dept_name = d.dept_name
WHERE d.budget >= 85000
  AND d.dept_name NOT IN (SELECT c2.dept_name FROM course c2 WHERE c2.credits > 4)
ORDER BY d.dept_name;"""},
    ],
    "university_course_gpa_and_prereqs": [
        {"sql": """SELECT c.course_id, c.title, c.dept_name,
  (SELECT COUNT(*) FROM takes t WHERE t.course_id = c.course_id AND t.grade = 'A') AS a_count,
  (SELECT AVG(gv.value) FROM takes t2 JOIN grade_value gv ON gv.grade = t2.grade WHERE t2.course_id = c.course_id) AS avg_gpa
FROM course c WHERE c.credits >= 4 AND c.title <= 'Course Title 0800'
  AND c.course_id IN (SELECT p.course_id FROM prereq p)
ORDER BY c.course_id;"""},
        {"sql": """WITH a_counts AS (
  SELECT course_id, COUNT(*) AS a_count FROM takes WHERE grade = 'A' GROUP BY course_id
), gpa AS (
  SELECT t.course_id, AVG(gv.value) AS avg_gpa
  FROM takes t JOIN grade_value gv ON gv.grade = t.grade GROUP BY t.course_id
)
SELECT c.course_id, c.title, c.dept_name, COALESCE(a.a_count, 0) AS a_count, g.avg_gpa
FROM course c
JOIN (SELECT DISTINCT course_id FROM prereq) p ON p.course_id = c.course_id
LEFT JOIN a_counts a ON a.course_id = c.course_id
LEFT JOIN gpa ON gpa.course_id = c.course_id
WHERE c.credits >= 4 AND c.title <= 'Course Title 0800'
  AND NOT EXISTS (SELECT 1 FROM department d WHERE d.dept_name = c.dept_name AND d.budget < 60000)
ORDER BY c.course_id;"""},
    ],
    "university_student_takes_multi_trap": [
        {"sql": """SELECT s.id, s.name, s.dept_name,
  (SELECT COUNT(*) FROM takes t WHERE t.id = s.id AND t.grade = 'A') AS a_grades,
  (SELECT COUNT(*) FROM takes t2 WHERE t2.id = s.id) AS total_taken
FROM student s WHERE s.tot_cred >= 100
  AND EXISTS (SELECT 1 FROM takes t3 WHERE t3.id = s.id AND t3.year = 2023)
ORDER BY s.id;"""},
        {"sql": """WITH take_counts AS (
  SELECT id, COUNT(*) AS total_taken, COUNT(*) FILTER (WHERE grade = 'A') AS a_grades
  FROM takes GROUP BY id
)
SELECT s.id, s.name, s.dept_name, COALESCE(t.a_grades, 0) AS a_grades,
  COALESCE(t.total_taken, 0) AS total_taken
FROM student s JOIN take_counts t ON t.id = s.id
WHERE s.tot_cred >= 100
  AND EXISTS (SELECT 1 FROM takes t3 WHERE t3.id = s.id AND t3.year = 2023)
  AND NOT EXISTS (SELECT 1 FROM course c2 WHERE c2.dept_name = s.dept_name AND c2.credits > 4)
ORDER BY s.id;"""},
        {"sql": """WITH take_counts AS (
  SELECT id, COUNT(*) AS total_taken, COUNT(*) FILTER (WHERE grade = 'A') AS a_grades
  FROM takes GROUP BY id
)
SELECT s.id, s.name, s.dept_name, COALESCE(t.a_grades, 0) AS a_grades,
  COALESCE(t.total_taken, 0) AS total_taken
FROM student s JOIN take_counts t ON t.id = s.id
WHERE s.tot_cred >= 100
  AND EXISTS (SELECT 1 FROM takes t3 WHERE t3.id = s.id AND t3.year = 2023)
  AND s.dept_name NOT IN (SELECT c2.dept_name FROM course c2 WHERE c2.credits > 4)
ORDER BY s.id;"""},
    ],
    "university_course_takes_subqueries": [
        {"sql": """SELECT c.course_id, c.title, c.dept_name,
  (SELECT COUNT(*) FROM takes t WHERE t.course_id = c.course_id AND t.grade = 'A') AS a_count,
  (SELECT COUNT(*) FROM takes t2 WHERE t2.course_id = c.course_id) AS total_enrolled
FROM course c
WHERE c.credits >= 4 AND c.title <= 'Course Title 0800'
  AND c.course_id NOT IN (SELECT t3.course_id FROM takes t3 WHERE t3.grade IS NULL AND t3.year = 2023 AND t3.semester = 'Fall')
  AND c.dept_name NOT IN (SELECT d.dept_name FROM department d WHERE d.budget < 50000)
ORDER BY c.course_id;"""},
        {"sql": """WITH take_counts AS (
  SELECT course_id, COUNT(*) AS total_enrolled,
    COUNT(*) FILTER (WHERE grade = 'A') AS a_count
  FROM takes GROUP BY course_id
)
SELECT c.course_id, c.title, c.dept_name,
  COALESCE(t.a_count, 0) AS a_count,
  COALESCE(t.total_enrolled, 0) AS total_enrolled
FROM course c
LEFT JOIN take_counts t ON t.course_id = c.course_id
WHERE c.credits >= 4 AND c.title <= 'Course Title 0800'
  AND NOT EXISTS (
    SELECT 1 FROM takes t3
    WHERE t3.course_id = c.course_id AND t3.grade IS NULL
      AND t3.year = 2023 AND t3.semester = 'Fall'
  )
  AND NOT EXISTS (
    SELECT 1 FROM department d
    WHERE d.dept_name = c.dept_name AND d.budget < 50000
  )
ORDER BY c.course_id;"""},
    ],
}


class ReadThroughWriteTempLLMCache:
    """
    Reads from the official Effi-SQL SQLite cache in pure read-only mode (when ``use_cache=True``)
    and writes any new demo completions into a writable temp SQLite cache so the
    official benchmark cache is never mutated and read-only mounts never fail.
    """

    def __init__(self, use_cache: bool = True, tmp_cache_path: Optional[str] = None):
        self.use_cache = use_cache
        self._official_path: Optional[str] = None
        official_path = EFFI_CACHE_DIR / "llm.sqlite"
        if use_cache and official_path.is_file():
            self._official_path = str(official_path)
        writable_path = tmp_cache_path or os.path.join(
            tempfile.gettempdir(), "lasso_web_demo_llm_cache.sqlite"
        )
        self._local = LLMCache(writable_path)

    def _query_official_readonly(self, *keys: str) -> Optional[Dict[str, Any]]:
        if not self._official_path:
            return None
        valid_keys = [k for k in keys if k]
        if not valid_keys:
            return None
        placeholders = ",".join("?" for _ in valid_keys)
        uri = f"file:{self._official_path}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True, timeout=5, check_same_thread=False)
        try:
            rows = conn.execute(
                f"SELECT cache_key, response_text, usage_json, latency_s, finish_reason "
                f"FROM llm_cache WHERE cache_key IN ({placeholders})",
                tuple(valid_keys),
            ).fetchall()
        finally:
            conn.close()
        by_key = {row[0]: row for row in rows}
        for key in valid_keys:
            row = by_key.get(key)
            if row is None:
                continue
            finish_reason = row[4]
            if (finish_reason or "").upper() == "MAX_TOKENS" or not (row[1] or "").strip():
                continue
            return {
                "text": row[1],
                "usage": json.loads(row[2]),
                "latency_s": float(row[3] or 0.0),
                "finish_reason": finish_reason,
                "cached": True,
            }
        return None

    def get(self, *keys: str) -> Optional[Dict[str, Any]]:
        if not self.use_cache:
            return None
        try:
            hit = self._query_official_readonly(*keys)
            if hit is not None:
                return hit
        except Exception:
            pass
        return self._local.get(*keys)

    def put(self, key: str, model: str, result: Dict[str, Any]) -> None:
        try:
            self._local.put(key, model, result)
        except Exception:
            pass


def _serialize_val(val: Any) -> Any:
    if val is None or isinstance(val, (int, float, str, bool)):
        return val
    if isinstance(val, (bytes, bytearray, memoryview)):
        return bytes(val).decode("utf-8", errors="replace")
    return str(val)


def _norm_sql_compare(sql: str) -> str:
    text = re.sub(r"--.*?$", "", sql or "", flags=re.MULTILINE)
    return " ".join(text.strip().rstrip(";").lower().split())


def _load_effi_records() -> Dict[str, Dict[str, Any]]:
    if not EFFI_DATA_PATH.is_file():
        return {}
    try:
        with EFFI_DATA_PATH.open("r", encoding="utf-8") as fh:
            items = json.load(fh)
        return {str(item["id"]): item for item in items}
    except Exception:
        return {}


_EFFI_RECORDS_BY_ID: Optional[Dict[str, Dict[str, Any]]] = None
_ABLATION_RECORDS_BY_ID: Optional[Dict[str, Dict[str, Any]]] = None
_MODELS_CACHE: Optional[Dict[str, Any]] = None


def get_effi_records() -> Dict[str, Dict[str, Any]]:
    global _EFFI_RECORDS_BY_ID
    if _EFFI_RECORDS_BY_ID is None:
        _EFFI_RECORDS_BY_ID = _load_effi_records()
    return _EFFI_RECORDS_BY_ID


def get_ablation_records() -> Dict[str, Dict[str, Any]]:
    global _ABLATION_RECORDS_BY_ID
    if _ABLATION_RECORDS_BY_ID is None:
        records: Dict[str, Dict[str, Any]] = {}
        rec_path = EFFI_DIR / "results" / "bird_full_ablation_with" / "records.jsonl"
        if rec_path.is_file():
            try:
                with rec_path.open("r", encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line:
                            continue
                        obj = json.loads(line)
                        if "id" in obj:
                            records[str(obj["id"])] = obj
            except Exception:
                pass
        _ABLATION_RECORDS_BY_ID = records
    return _ABLATION_RECORDS_BY_ID

LOW_COST_DEFAULT_MODEL = "gemini-3.1-flash-lite"

_FALLBACK_MODELS: List[Dict[str, Any]] = [
    {
        "id": "gemini-3.1-flash-lite",
        "display_name": "Gemini 3.1 Flash-Lite",
        "description": "Fast, cost-efficient Gemini 3.1 Flash-Lite model.",
        "is_default": True,
    },
    {
        "id": "gemini-3.5-flash-lite",
        "display_name": "Gemini 3.5 Flash-Lite",
        "description": "Gemini 3.5 Flash-Lite model.",
        "is_default": False,
    },
    {
        "id": "gemini-3.5-flash",
        "display_name": "Gemini 3.5 Flash",
        "description": "Gemini 3.5 Flash model.",
        "is_default": False,
    },
    {
        "id": "gemini-3.8-flash",
        "display_name": "Gemini 3.8 Flash",
        "description": "Gemini 3.8 Flash model.",
        "is_default": False,
    },
    {
        "id": "gemini-3.1-pro-preview",
        "display_name": "Gemini 3.1 Pro Preview",
        "description": "Gemini 3.1 Pro reasoning model.",
        "is_default": False,
    },
]

_EXCLUDED_MODEL_KEYWORDS = (
    "embedding",
    "imagen",
    "veo",
    "tts",
    "audio",
    "native-audio",
    "live",
    "robotics",
    "aqa",
    "bisect",
    "computer-use",
    "deep-research",
    "image",
    "nano-banana",
    "transcribe",
    "omni",
    "gemini-2.0",
    "gemini-2.5",
)


def _classify_model(model_id: str, display_name: str, description: str) -> Dict[str, Any]:
    lid = model_id.lower()
    if "flash-lite" in lid:
        rank = 0 if lid == "gemini-3.1-flash-lite" else (1 if "3.1" in lid else (2 if "3.5" in lid else 3))
    elif "flash" in lid:
        rank = 10 if "3.5" in lid else (11 if "3." in lid else 12)
    elif "gemma" in lid:
        rank = 20
    elif "pro" in lid:
        rank = 30
    else:
        rank = 25
    return {
        "id": model_id,
        "display_name": display_name or model_id,
        "description": (description or "")[:180],
        "_rank": rank,
    }


def get_available_models(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch live available Gemini models for text/SQL generation and select the lowest-cost default."""
    global _MODELS_CACHE
    if _MODELS_CACHE is not None and not force_refresh:
        return _MODELS_CACHE

    api_key = os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip()
    if api_key:
        try:
            # Model discovery is an optional server-side convenience. The key is
            # read only from the process environment and is never bundled or returned.
            from urllib.request import Request, urlopen
            url = f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=200&key={api_key}"
            with urlopen(Request(url, method="GET"), timeout=6) as resp:
                payload = json.load(resp)
            models_raw = payload.get("models") or []
            parsed: List[Dict[str, Any]] = []
            seen_ids: set[str] = set()
            for m in models_raw:
                methods = m.get("supportedGenerationMethods") or []
                if "generateContent" not in methods:
                    continue
                raw_name = str(m.get("name") or "")
                mid = raw_name.split("/")[-1] if "/" in raw_name else raw_name
                lid = mid.lower()
                if not mid or mid in seen_ids:
                    continue
                if any(bad in lid for bad in _EXCLUDED_MODEL_KEYWORDS):
                    continue
                if not (lid.startswith("gemini-") or lid.startswith("gemma-")):
                    continue
                seen_ids.add(mid)
                parsed.append(
                    _classify_model(
                        mid,
                        str(m.get("displayName") or mid),
                        str(m.get("description") or ""),
                    )
                )

            if parsed:
                parsed.sort(key=lambda item: (item["_rank"], item["id"]))
                # Pick lowest-cost default: prefer gemini-2.5-flash-lite if available, else first flash-lite
                default_id = next(
                    (x["id"] for x in parsed if x["id"] == LOW_COST_DEFAULT_MODEL),
                    next(
                        (x["id"] for x in parsed if "flash-lite" in x["id"].lower()),
                        parsed[0]["id"],
                    ),
                )
                out_models = []
                for item in parsed:
                    clean = {k: v for k, v in item.items() if k != "_rank"}
                    clean["is_default"] = clean["id"] == default_id
                    out_models.append(clean)
                _MODELS_CACHE = {
                    "models": out_models,
                    "default_model": default_id,
                    "live_fetched": True,
                }
                return _MODELS_CACHE
        except Exception:
            pass

    _MODELS_CACHE = {
        "models": [dict(m) for m in _FALLBACK_MODELS],
        "default_model": LOW_COST_DEFAULT_MODEL,
        "live_fetched": False,
    }
    return _MODELS_CACHE


def _get_cached_or_dump_ddl(db: str) -> Tuple[str, str]:
    try:
        return dump_schema(db, refresh=False)
    except Exception:
        real_path = EFFI_CACHE_DIR / "ddl" / f"{db}.real.sql"
        lasso_path = EFFI_CACHE_DIR / "ddl" / f"{db}.lasso.sql"
        real_ddl = real_path.read_text(encoding="utf-8") if real_path.is_file() else ""
        lasso_ddl = lasso_path.read_text(encoding="utf-8") if lasso_path.is_file() else ""
        return real_ddl, lasso_ddl


def check_postgres_live(db: str = "university") -> bool:
    try:
        conn = psycopg2.connect(connect_timeout=2, **pg_config_for_db(db))
        conn.close()
        return True
    except Exception:
        return False


def get_presets_payload(check_live_databases: bool = True) -> Dict[str, Any]:
    ddl_by_db: Dict[str, str] = {}
    for db_info in LIVE_PG_DATABASES:
        real_ddl, _ = _get_cached_or_dump_ddl(db_info["id"])
        ddl_by_db[db_info["id"]] = real_ddl

    presets: List[Dict[str, Any]] = []
    # University examples replay checked-in SQL candidates without a user key.
    repair_showcase_university_keys = {
        "university_dept_takes_null_trap",
        "university_student_takes_multi_trap",
    }
    for university_preset in UNIVERSITY_PRESETS:
        if university_preset["key"] not in repair_showcase_university_keys:
            continue
        entry = dict(university_preset)
        entry["schema"] = ddl_by_db.get(entry["db"], "")
        if entry["schema"] and UNIVERSITY_RECORDED_SQL.get(entry["key"]):
            entry["candidate_source"] = "recorded_sql"
            presets.append(entry)

    # Add Effi-SQL showcase presets (from benchmark metadata)
    # These replay recorded benchmark responses without an API key.
    effi_records = get_effi_records()
    seen_preset_keys = set()
    for meta in EFFI_SHOWCASE_META:
        effi_id = meta["effi_id"]
        preset_key = f"effi_{effi_id}"
        if preset_key in seen_preset_keys:
            continue
        seen_preset_keys.add(preset_key)
        rec = effi_records.get(effi_id)
        if not rec:
            continue
        ablation = get_ablation_records().get(effi_id)
        replay_attempts = (ablation or {}).get("attempts") or []
        # A replay preset needs a usable recorded response for
        # every recorded round and the recorded sequence must end in success.
        if len(replay_attempts) < 2 or any(
            not ((att.get("raw_response") or "").strip() or (att.get("sql") or "").strip())
            for att in replay_attempts
        ):
            continue
        def attempt_was_rejected(att: Dict[str, Any]) -> bool:
            lasso_status = (att.get("lasso") or {}).get("status")
            real_status = (att.get("real_db") or {}).get("status")
            return bool(
                lasso_status == "REFUTED"
                or real_status == "NEQ"
                or att.get("static_error")
                or att.get("no_rewrite")
            )

        # Every later cached answer must have a recorded rejection that would
        # have advanced the repair loop. Infra failures cannot justify a repair.
        if not all(attempt_was_rejected(att) for att in replay_attempts[:-1]):
            continue
        if (replay_attempts[-1].get("lasso") or {}).get("status") != "VERIFIED":
            continue
        db = str(rec.get("db") or rec.get("database") or "").strip()
        if not db:
            continue
        # Get schema for this database
        real_ddl, _ = _get_cached_or_dump_ddl(db)
        entry = {
            "key": preset_key,
            "effi_id": effi_id,
            "category": meta["category"],
            "badge": meta["badge"],
            "title": meta["title"],
            "story": meta["story"],
            "db": db,
            "difficulty": "showcase",
            "base_sql": rec.get("base_sql", ""),
            "human_gold_sql": rec.get("optimized_sql", ""),
            "schema": real_ddl,
            "offline_replay": True,
            "candidate_source": "recorded_candidates",
        }
        presets.append(entry)

    databases_out = []
    live_by_db: Dict[str, bool] = {}
    for db_info in LIVE_PG_DATABASES:
        entry = dict(db_info)
        entry["live_pg"] = (
            check_postgres_live(db_info["id"]) if check_live_databases else False
        )
        live_by_db[db_info["id"]] = entry["live_pg"]
        entry["schema"] = ddl_by_db.get(db_info["id"], "")
        databases_out.append(entry)

    models_info = get_available_models()

    return {
        "databases": databases_out,
        "presets": presets,
        "models": models_info["models"],
        "default_model": models_info["default_model"],
        "models_live_fetched": models_info["live_fetched"],
        "backend_status": {
            "postgres_live": live_by_db.get("university", False),
            "gemini_key_configured": False,
            "default_model": models_info["default_model"],
            "default_thinking": DEFAULT_THINKING,
        },
    }


def _eval_sql_literal(node: Any) -> Any:
    if isinstance(node, exp.Null):
        return None
    if isinstance(node, exp.Boolean):
        return bool(node.this)
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        raw = str(node.this.this)
        try:
            return -float(raw) if "." in raw else -int(raw)
        except Exception:
            return f"-{raw}"
    if isinstance(node, exp.Literal):
        if node.is_string:
            return str(node.this)
        raw = str(node.this)
        try:
            return float(raw) if "." in raw else int(raw)
        except Exception:
            return raw
    return node.sql()


def _parse_inserts_to_tables(insert_statements: List[str], dialect: str = "postgres") -> List[Dict[str, Any]]:
    """Convert INSERT INTO statements into structured table grids without extra DB calls."""
    if not insert_statements:
        return []
    tables: Dict[str, Dict[str, Any]] = {}
    read_dialect = "sqlite" if dialect == "sqlite" else "postgres"
    for stmt in insert_statements:
        if not stmt or not stmt.strip():
            continue
        try:
            parsed = sqlglot.parse_one(stmt, read=read_dialect)
        except Exception:
            continue
        if not isinstance(parsed, exp.Insert):
            continue
        target = parsed.this
        if isinstance(target, exp.Schema):
            tname = target.this.name if isinstance(target.this, exp.Table) else str(target.this)
            cols = [c.name for c in target.expressions]
        elif isinstance(target, exp.Table):
            tname = target.name
            cols = []
        else:
            continue
        vals_expr = parsed.expression
        if not isinstance(vals_expr, exp.Values):
            continue
        for tup in vals_expr.expressions:
            row = [_serialize_val(_eval_sql_literal(x)) for x in tup.expressions]
            row_cols = cols if cols and len(cols) == len(row) else [f"col_{i + 1}" for i in range(len(row))]
            entry = tables.get(tname)
            if entry is None:
                entry = {"table_name": tname, "columns": row_cols, "rows": [], "total_rows": 0}
                tables[tname] = entry
            if entry["total_rows"] < 50:
                entry["rows"].append(row)
            entry["total_rows"] += 1
    return list(tables.values())


def _get_query_column_names(
    dialect: str,
    ddl_lasso: str,
    base_sql: str,
    pred_sql: str,
) -> Tuple[List[str], List[str]]:
    """Fetch output column names once per attempt via cursor.description on an empty schema."""
    base_cols: List[str] = []
    pred_cols: List[str] = []
    try:
        with DBConnection(dialect=dialect, schema=ddl_lasso, dataset="") as conn:
            cur = conn.cursor()
            for q_sql, target in ((base_sql, "base"), (pred_sql, "pred")):
                if not q_sql or not q_sql.strip():
                    continue
                try:
                    if dialect != "sqlite":
                        cur.execute("SAVEPOINT col_probe_q;")
                        cur.execute("SET LOCAL statement_timeout = 2000;")
                    cur.execute(q_sql)
                    cols = [d[0] for d in (cur.description or [])]
                    if target == "base":
                        base_cols = cols
                    else:
                        pred_cols = cols
                    if dialect != "sqlite":
                        cur.execute("ROLLBACK TO SAVEPOINT col_probe_q;")
                        cur.execute("RELEASE SAVEPOINT col_probe_q;")
                except Exception:
                    if dialect != "sqlite":
                        try:
                            cur.execute("ROLLBACK TO SAVEPOINT col_probe_q;")
                            cur.execute("RELEASE SAVEPOINT col_probe_q;")
                        except Exception:
                            pass
            cur.close()
    except Exception:
        pass
    return base_cols, pred_cols


def _rows_to_grid(
    columns: List[str],
    rows_raw: Optional[List[Any]],
    error: Optional[str] = None,
) -> Dict[str, Any]:
    if error and rows_raw is None:
        return {"columns": [], "rows": [], "total_rows": 0, "error": error}
    rows_list = list(rows_raw or [])
    width = len(rows_list[0]) if rows_list else len(columns)
    resolved_cols = (
        columns
        if columns and (not rows_list or len(columns) == width)
        else [f"col_{i + 1}" for i in range(width)]
    )
    return {
        "columns": resolved_cols,
        "rows": [[_serialize_val(v) for v in r] for r in rows_list[:ROW_PREVIEW_LIMIT]],
        "total_rows": len(rows_list),
        "error": error,
    }


def _inspect_counterexample_tables(
    dialect: str,
    ddl_lasso: str,
    dataset_sql: str,
    base_sql: str,
    pred_sql: str,
) -> Dict[str, Any]:
    """
    Execute a counterexample dataset on PGlite ('postgres') or SQLite ('sqlite')
    to extract populated relational tables and column-labeled result grids.
    """
    populated_tables: List[Dict[str, Any]] = []
    base_grid: Dict[str, Any] = {"columns": [], "rows": [], "total_rows": 0, "error": None}
    pred_grid: Dict[str, Any] = {"columns": [], "rows": [], "total_rows": 0, "error": None}

    try:
        with DBConnection(dialect=dialect, schema=ddl_lasso, dataset=dataset_sql) as conn:
            cur = conn.cursor()
            if dialect == "sqlite":
                cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
                tbl_names = [r[0] for r in cur.fetchall()]
            else:
                cur.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
                )
                tbl_names = [r[0] for r in cur.fetchall()]

            for tname in tbl_names:
                try:
                    q_ident = f'"{tname}"'
                    cur.execute(f"SELECT * FROM {q_ident}")
                    cols = [d[0] for d in (cur.description or [])]
                    all_rows = cur.fetchall()
                    if all_rows:
                        populated_tables.append(
                            {
                                "table_name": tname,
                                "columns": cols,
                                "rows": [[_serialize_val(v) for v in r] for r in all_rows[:50]],
                                "total_rows": len(all_rows),
                            }
                        )
                except Exception:
                    if dialect != "sqlite":
                        conn.rollback()
                    continue

            for q_sql, target_grid in ((base_sql, base_grid), (pred_sql, pred_grid)):
                if not q_sql or not q_sql.strip():
                    continue
                try:
                    if dialect != "sqlite":
                        cur.execute("SAVEPOINT cex_inspect_q;")
                        cur.execute("SET LOCAL statement_timeout = 3000;")
                    cur.execute(q_sql)
                    cols = [d[0] for d in (cur.description or [])]
                    all_rows = cur.fetchall() if cur.description else []
                    target_grid["columns"] = cols
                    target_grid["rows"] = [[_serialize_val(v) for v in r] for r in all_rows[:ROW_PREVIEW_LIMIT]]
                    target_grid["total_rows"] = len(all_rows)
                    if dialect != "sqlite":
                        cur.execute("ROLLBACK TO SAVEPOINT cex_inspect_q;")
                        cur.execute("RELEASE SAVEPOINT cex_inspect_q;")
                except Exception as exc:
                    target_grid["error"] = str(exc)
                    if dialect != "sqlite":
                        try:
                            cur.execute("ROLLBACK TO SAVEPOINT cex_inspect_q;")
                            cur.execute("RELEASE SAVEPOINT cex_inspect_q;")
                        except Exception:
                            pass
            cur.close()
    except Exception:
        pass

    return {
        "tables": populated_tables,
        "base_result_table": base_grid,
        "pred_result_table": pred_grid,
    }


def _fetch_live_result_comparison(
    db: str,
    base_sql: str,
    final_sql: str,
    timeout_ms: int = 20000,
) -> Dict[str, Dict[str, Any]]:
    """Execute base_sql and final_sql on the live PostgreSQL DB and return tabular result grids."""
    base_grid: Dict[str, Any] = {"columns": [], "rows": [], "total_rows": 0, "error": None}
    final_grid: Dict[str, Any] = {"columns": [], "rows": [], "total_rows": 0, "error": None}
    same_sql = _norm_sql_compare(base_sql) == _norm_sql_compare(final_sql)
    try:
        conn = psycopg2.connect(connect_timeout=4, **pg_config_for_db(db))
        conn.set_session(readonly=True, autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute(f"SET statement_timeout = {int(timeout_ms)}")
                try:
                    cur.execute(base_sql.strip().rstrip(";"))
                    b_cols = [d[0] for d in (cur.description or [])]
                    b_rows = cur.fetchall() if cur.description else []
                    base_grid = _rows_to_grid(b_cols, b_rows)
                except Exception as exc:
                    base_grid = _rows_to_grid([], None, error=str(exc))

                if same_sql:
                    final_grid = dict(base_grid)
                else:
                    try:
                        cur.execute(final_sql.strip().rstrip(";"))
                        f_cols = [d[0] for d in (cur.description or [])]
                        f_rows = cur.fetchall() if cur.description else []
                        final_grid = _rows_to_grid(f_cols, f_rows)
                    except Exception as exc:
                        final_grid = _rows_to_grid([], None, error=str(exc))
        finally:
            conn.close()
    except Exception as exc:
        err_str = f"PostgreSQL execution error: {exc}"
        base_grid["error"] = err_str
        final_grid["error"] = err_str
    return {"base_result_table": base_grid, "final_result_table": final_grid}


def _compile_validate_sql(
    sql: str,
    dialect: str,
    db_id: str,
    is_live_pg: bool,
    ddl_lasso: str,
) -> Optional[str]:
    """
    Validate SQL syntax and compile against the target database/schema BEFORE calling the LLM.
    Returns an error string if invalid, or None if valid.
    """
    read_dialect = "sqlite" if dialect == "sqlite" else "postgres"
    try:
        parsed = [n for n in sqlglot.parse(sql, read=read_dialect) if n is not None]
    except Exception as exc:
        clean_err = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
        return f"SQL syntax parse error: {clean_err}"

    if len(parsed) != 1:
        return f"Expected exactly 1 SQL statement, got {len(parsed)}."

    allowed = (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)
    if not isinstance(parsed[0], allowed):
        return f"Only read-only SELECT queries are supported (got {type(parsed[0]).__name__})."

    stmt = sql.strip().rstrip(";")

    if is_live_pg:
        try:
            conn = psycopg2.connect(connect_timeout=4, **pg_config_for_db(db_id))
            conn.set_session(readonly=True, autocommit=True)
            try:
                with conn.cursor() as cur:
                    cur.execute("SET statement_timeout = 10000")
                    cur.execute("EXPLAIN " + stmt)
            finally:
                conn.close()
            return None
        except Exception as exc:
            return f"PostgreSQL compilation error on '{db_id}': {exc}"

    # Offline compilation check against consolidated schema (PGlite or SQLite)
    try:
        compile_sql = dequote_sql(stmt, dialect="postgres") if dialect == "postgres" else stmt
        with DBConnection(dialect=dialect, schema=ddl_lasso, dataset="") as conn:
            cur = conn.cursor()
            if dialect == "sqlite":
                cur.execute("EXPLAIN QUERY PLAN " + compile_sql)
            else:
                cur.execute("SAVEPOINT sql_compile_chk;")
                cur.execute("SET LOCAL statement_timeout = 3000;")
                cur.execute("EXPLAIN " + compile_sql)
                cur.execute("ROLLBACK TO SAVEPOINT sql_compile_chk;")
                cur.execute("RELEASE SAVEPOINT sql_compile_chk;")
            cur.close()
        return None
    except Exception as exc:
        return f"Schema compilation error ({dialect}): {exc}"


def _load_or_generate_lasso_suite(
    db: str,
    ddl_lasso: str,
    sql_lasso: str,
    dialect: str,
    use_cache: bool,
) -> Tuple[List[Dataset], Optional[str], bool]:
    """
    Generate (or load from Effi-SQL cache if ``use_cache=True``) a LASSO dataset suite.
    Returns ``(datasets, error, from_cache)``.
    """
    if use_cache and dialect == "postgres":
        key = hashlib.sha256(f"{db}\n{LASSO_SEED}\n{ddl_lasso}\n{sql_lasso}".encode("utf-8")).hexdigest()[:32]
        cache_file = EFFI_CACHE_DIR / "lasso" / db / f"{key}.json"
        if cache_file.is_file():
            try:
                payload = json.loads(cache_file.read_text(encoding="utf-8"))
                datasets = [Dataset.from_dict(item) for item in payload.get("datasets", [])]
                if datasets:
                    return datasets, payload.get("error"), True
            except Exception:
                pass

    try:
        with open(os.devnull, "w") as devnull, contextlib.redirect_stdout(devnull):
            sql_for_gen = sql_lasso
            if dialect == "sqlite":
                try:
                    sql_for_gen = normalize_sql(sql_lasso, ddl_lasso, dialect="sqlite", mock_time=True, augment_order=True)
                except Exception:
                    sql_for_gen = sql_lasso
            datasets = generate_datasets(ddl_lasso, sql_for_gen, seed=LASSO_SEED)
        return datasets, None, False
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}", False


def _fmt_pct(matched: int, total: int) -> str:
    if total <= 0:
        return "0%"
    return f"{round((matched / total) * 100)}%"


def _build_critical_tail_prompt(
    prompt_body: str,
    attempts_history: List[Dict[str, Any]],
    attempt_no: int,
) -> str:
    """Append all prior attempts and firm non-repetition instructions at the end of the prompt."""
    sections = [prompt_body.rstrip()]
    if attempts_history:
        hist_lines = [
            "### All Previously Attempted SQL Queries (DO NOT REPEAT OR RETURN ANY OF THESE)"
        ]
        for item in attempts_history:
            a_no = item.get("attempt")
            st = item.get("status", "")
            matched = item.get("matched", 0)
            total = item.get("total", 0)
            reason = item.get("reason") or ""
            score_txt = _fmt_pct(matched, total) if total > 0 else "0%"
            hist_lines.append(
                f"#### Attempt #{a_no} ({st}, {score_txt} matched"
                + (f" - {reason}" if reason else "")
                + ")"
            )
            hist_lines.append("```sql")
            hist_lines.append((item.get("sql") or "(no SQL)").strip())
            hist_lines.append("```")
        sections.append("\n".join(hist_lines))

    sections.append(
        "\n".join(
            [
                f"### CRITICAL INSTRUCTIONS FOR ATTEMPT #{attempt_no} (MUST FOLLOW)",
                "1. NEVER return the Original slow query unchanged or identically copied: you MUST produce a genuinely optimized SQL rewrite (such as CTE pre-aggregation, derived tables, window functions, or join unnesting).",
                "2. NEVER repeat or reuse any previously attempted SQL query listed above that already failed or was rejected.",
                "3. Fix ALL semantic failures shown above (check NULL handling, empty groups/tables, duplicate rows, and unmatched join keys).",
                "4. Return ONLY one complete, valid PostgreSQL SELECT statement inside a single ```sql fenced block with no explanations outside the block.",
            ]
        )
    )
    return "\n\n".join(sections)


def stream_lasso_opt_workflow(
    params: Dict[str, Any],
    emit: Callable[[str, Dict[str, Any]], None],
) -> None:
    """
    Execute the complete LASSO-Opt CEGIS workflow and stream live step updates via ``emit(event_type, data)``.
    """
    t_workflow_start = time.perf_counter()

    db_id = str(params.get("db") or "university").strip()
    raw_schema_input = str(params.get("schema") or "").strip()
    raw_base_sql_input = str(params.get("base_sql") or "").strip()
    preset_key = str(params.get("preset_key") or "").strip()
    preset_effi_id = str(params.get("effi_id") or "").strip()
    models_info = get_available_models()
    model = str(params.get("model") or models_info["default_model"]).strip()
    requested_thinking = str(params.get("thinking") or "").strip().upper()
    if requested_thinking:
        thinking = requested_thinking
    elif "flash-lite" in model.lower() or model.startswith("gemini-2.") or "gemma" in model.lower():
        thinking = "NONE"
    else:
        thinking = DEFAULT_THINKING
    max_rounds = max(0, min(int(params.get("max_rounds", 10)), 10))
    use_cache = bool(params.get("use_cache", True))
    run_timing = bool(params.get("run_timing", True))
    explicit_api_key = str(params.get("api_key") or "").strip()

    if not raw_base_sql_input:
        emit(
            "workflow_error",
            {
                "message": "Slow SQL Query is required.",
                "is_sql_error": True,
                "sql_error": "Please enter a SQL query to optimize.",
                "target": "base_sql",
            },
        )
        return

    db_meta = next((d for d in LIVE_PG_DATABASES if d["id"] == db_id), None)
    if db_meta is None:
        valid_dbs = ", ".join(d["id"] for d in LIVE_PG_DATABASES)
        emit(
            "workflow_error",
            {"message": f"Unknown database '{db_id}'. Please select a loaded database ({valid_dbs})."},
        )
        return

    is_live_pg = bool(db_meta["live_pg"] and check_postgres_live(db_id))
    dialect = str(db_meta["dialect"])

    # Match against official Effi-SQL record if unmodified so prompt hashes align with cache
    effi_rec = get_effi_records().get(preset_effi_id) if preset_effi_id else None
    if effi_rec and _norm_sql_compare(effi_rec.get("base_sql", "")) == _norm_sql_compare(raw_base_sql_input):
        base_sql = effi_rec["base_sql"]
        human_gold_sql = effi_rec.get("optimized_sql", "")
    else:
        effi_rec = None
        base_sql = raw_base_sql_input
        human_gold_sql = ""

    # Preset identifiers are client supplied. Only honor their recorded sequence
    # chains when the submitted SQL is still the canonical preset SQL.
    preset_by_key: Dict[str, Dict[str, Any]] = {}
    for p in get_presets_payload(check_live_databases=False).get("presets", []):
        preset_by_key[str(p.get("key"))] = p
    requested_preset = preset_by_key.get(preset_key)
    preset_sql_matches = bool(
        requested_preset
        and _norm_sql_compare(raw_base_sql_input)
        == _norm_sql_compare(str(requested_preset.get("base_sql") or ""))
        and db_id == str(requested_preset.get("db") or "")
        and " ".join(raw_schema_input.split())
        == " ".join(str(requested_preset.get("schema") or "").split())
    )
    if not preset_sql_matches:
        preset_key = ""
        preset_effi_id = ""
    else:
        preset_effi_id = str(requested_preset.get("effi_id") or "")
    is_offline_replay = bool(
        preset_sql_matches and requested_preset.get("offline_replay") and use_cache
    )
    if not is_offline_replay and not explicit_api_key:
        emit(
            "workflow_error",
            {
                "message": "A Gemini API key is required to run a custom query.",
                "target": "api_key",
            },
        )
        return

    # ------------------------------------------------------------------
    # STEP 1: Consolidate Schema DDL & Compile/Validate SQL Before LLM
    # ------------------------------------------------------------------
    step_prep_id = "step_prepare"
    emit(
        "step_update",
        {
            "id": step_prep_id,
            "phase": "prepare",
            "title": "Step 1: Consolidating Schema DDL & Compiling Input SQL",
            "status": "running",
            "detail": f"Compiling and validating SQL against {db_meta['label']}...",
        },
    )
    t_step = time.perf_counter()

    try:
        if is_live_pg:
            real_ddl, ddl_lasso = _get_cached_or_dump_ddl(db_id)
            if not real_ddl and raw_schema_input:
                real_ddl = consolidate_ddl(raw_schema_input, dialect="postgres", for_lasso=False)
                ddl_lasso = consolidate_ddl(
                    raw_schema_input, dialect="postgres", for_lasso=True, include_foreign_keys=False
                )
        else:
            if not raw_schema_input:
                emit(
                    "workflow_error",
                    {"message": "Database Schema (DDL) is required when using Custom Schema mode."},
                )
                return
            if dialect == "postgres":
                real_ddl = consolidate_ddl(raw_schema_input, dialect="postgres", for_lasso=False) or raw_schema_input
                ddl_lasso = (
                    consolidate_ddl(
                        raw_schema_input, dialect="postgres", for_lasso=True, include_foreign_keys=False
                    )
                    or raw_schema_input
                )
            else:
                real_ddl = raw_schema_input
                ddl_lasso = raw_schema_input

        # Compile & validate input SQL before sending anything to the LLM
        compile_err = _compile_validate_sql(
            sql=base_sql,
            dialect=dialect,
            db_id=db_id,
            is_live_pg=False,
            ddl_lasso=ddl_lasso,
        )
        if compile_err:
            prep_ms = round((time.perf_counter() - t_step) * 1000, 1)
            emit(
                "step_update",
                {
                    "id": step_prep_id,
                    "phase": "prepare",
                    "title": "Step 1: Consolidating Schema DDL & Compiling Input SQL",
                    "status": "error",
                    "elapsed_ms": prep_ms,
                    "detail": f"SQL compilation failed before LLM call: {compile_err}",
                },
            )
            emit(
                "workflow_error",
                {
                    "message": f"Invalid SQL query (stopped before LLM call): {compile_err}",
                    "is_sql_error": True,
                    "sql_error": compile_err,
                    "target": "base_sql",
                },
            )
            return

        if effi_rec is not None and effi_rec.get("base_explain_analyze"):
            plan_obj = effi_rec.get("base_explain_analyze")
            plan_source = "Benchmark EXPLAIN ANALYZE"
        else:
            plan_obj = None
            plan_source = "Live PostgreSQL timing is reserved for the final step"

        plan_text = format_plan(plan_obj) if plan_obj else "(plan unavailable)"
        table_count = len(re.findall(r"\bCREATE\s+TABLE\b", ddl_lasso, flags=re.IGNORECASE))
        prep_ms = round((time.perf_counter() - t_step) * 1000, 1)

        emit(
            "step_update",
            {
                "id": step_prep_id,
                "phase": "prepare",
                "title": "Step 1: Consolidating Schema DDL & Compiling Input SQL",
                "status": "done",
                "elapsed_ms": prep_ms,
                "detail": f"SQL compiled cleanly against {table_count} table(s) (ready for {model})",
                "data": {
                    "table_count": table_count,
                    "dialect": dialect,
                    "live_pg": is_live_pg,
                    "sql_compiled": True,
                    "model": model,
                    "plan_source": plan_source,
                    "plan_text": plan_text,
                },
            },
        )
    except Exception as exc:
        emit(
            "step_update",
            {
                "id": step_prep_id,
                "phase": "prepare",
                "title": "Step 1: Consolidating Schema DDL & Extracting Query Plan",
                "status": "error",
                "detail": str(exc),
            },
        )
        emit("workflow_error", {"message": f"Schema preparation failed: {exc}"})
        return

    # ------------------------------------------------------------------
    # STEP 2: Synthesize 1-Way Reference LASSO Test Suite
    # ------------------------------------------------------------------
    step_suite_id = "step_lasso_suite"
    emit(
        "step_update",
        {
            "id": step_suite_id,
            "phase": "lasso_suite",
            "title": "Step 2: Synthesizing 1-Way Adversarial Test Suite from Slow Query",
            "status": "running",
            "detail": "Extracting AST predicates, equivalence classes, NULL traps, and join/aggregate boundaries...",
        },
    )
    t_step = time.perf_counter()

    base_lasso_sql = dequote_sql(base_sql, dialect="postgres") if dialect == "postgres" else base_sql
    is_tableless = not has_schema_tables(base_lasso_sql, ddl_lasso, dialect=dialect)

    if is_tableless:
        base_suite_raw: List[Dataset] = []
        merged_base_suite: List[Dataset] = []
        suite_err = None
        suite_cached = False
    else:
        base_suite_raw, suite_err, suite_cached = _load_or_generate_lasso_suite(
            db_id, ddl_lasso, base_lasso_sql, dialect=dialect, use_cache=use_cache
        )
        merged_base_suite = merge_datasets(base_suite_raw, drop_empty=True)

    suite_ms = round((time.perf_counter() - t_step) * 1000, 1)

    if not is_tableless and not merged_base_suite:
        detail = suite_err or "LASSO generated no non-empty datasets."
        emit(
            "step_update",
            {
                "id": step_suite_id,
                "phase": "lasso_suite",
                "title": "Step 2: Synthesizing 1-Way Adversarial Test Suite from Slow Query",
                "status": "error",
                "elapsed_ms": suite_ms,
                "detail": f"LASSO verification cannot start: {detail}",
                "data": {"num_datasets": 0, "error": detail},
            },
        )
        emit(
            "workflow_error",
            {
                "message": f"LASSO verification stopped before LLM optimization: {detail}",
                "target": "lasso_suite",
            },
        )
        return

    strategy_names = sorted({ds.strategy_name.split("_")[0] for ds in merged_base_suite if ds.strategy_name})

    suite_preview = []
    for i, ds in enumerate(merged_base_suite):
        inserts_list = list(ds.insert_statements or [])
        parsed_tables = _parse_inserts_to_tables(inserts_list, dialect=dialect)
        row_count = sum(t["total_rows"] for t in parsed_tables) or len(inserts_list)
        suite_preview.append(
            {
                "idx": i + 1,
                "dataset_idx": i + 1,
                "strategy": ds.strategy_name,
                "description": ds.description or "",
                "source": "1-way (Slow Query)",
                "num_inserts": len(inserts_list),
                "num_rows": row_count,
                "total_rows": row_count,
                "insert_sql": "\n".join(inserts_list),
                "tables": parsed_tables,
            }
        )

    emit(
        "step_update",
        {
            "id": step_suite_id,
            "phase": "lasso_suite",
            "title": "Step 2: Synthesizing 1-Way Adversarial Test Suite from Slow Query",
            "status": "done" if not suite_err else "warning",
            "elapsed_ms": suite_ms,
            "detail": (
                "Table-less query detected (direct evaluation)"
                if is_tableless
                else f"Prepared {len(merged_base_suite)} non-empty adversarial micro-databases across {len(strategy_names)} strategy families"
                + (" (cached)" if suite_cached else "")
            ),
            "data": {
                "num_datasets": len(merged_base_suite),
                "strategy_families": strategy_names,
                "suite_cached": suite_cached,
                "error": suite_err,
                "datasets_preview": suite_preview,
            },
        },
    )

    # ------------------------------------------------------------------
    # CEGIS OPTIMIZATION & VERIFICATION LOOP
    # ------------------------------------------------------------------
    tmp_llm_cache_path = os.path.join(tempfile.gettempdir(), "lasso_web_demo_llm_cache.sqlite")
    llm_client = GeminiClient(api_key=explicit_api_key or "NONE", cache_path=tmp_llm_cache_path)
    if not explicit_api_key:
        llm_client.api_key = ""
    llm_client.cache = ReadThroughWriteTempLLMCache(
        use_cache=use_cache, tmp_cache_path=tmp_llm_cache_path
    )

    replay_attempts: List[Dict[str, Any]] = []
    if use_cache and effi_rec is not None and preset_effi_id:
        abl_rec = get_ablation_records().get(preset_effi_id)
        if abl_rec and len(abl_rec.get("attempts") or []) > 1:
            replay_attempts = abl_rec.get("attempts") or []
    if use_cache and not replay_attempts and preset_key:
        replay_attempts = UNIVERSITY_RECORDED_SQL.get(preset_key, [])
    if replay_attempts:
        max_rounds = min(max_rounds, len(replay_attempts) - 1)

    initial_prompt = build_initial_prompt(real_ddl, base_sql, plan_text)
    previous_sql: Optional[str] = None
    feedback_text: Optional[str] = None
    last_semantic_feedback: Optional[str] = None
    verified_sql: Optional[str] = None
    attempt1_candidate_sql: Optional[str] = None
    total_tokens = 0
    total_llm_calls = 0
    total_cached_calls = 0
    attempts_summary: List[Dict[str, Any]] = []
    use_effi_exact_cache = bool(
        use_cache
        and effi_rec is not None
        and model == DEFAULT_MODEL
        and thinking == DEFAULT_THINKING
    )

    for round_idx in range(max_rounds + 1):
        attempt_no = round_idx + 1
        is_initial = round_idx == 0
        raw_prompt = (
            initial_prompt
            if is_initial
            else build_repair_prompt(real_ddl, base_sql, previous_sql, feedback_text or "", attempt_no)
        )
        prompt = (
            raw_prompt
            if use_effi_exact_cache
            else _build_critical_tail_prompt(raw_prompt, attempts_summary, attempt_no)
        )

        # ---- Substep A: LLM Candidate Generation / Repair ----
        step_llm_id = f"attempt_{attempt_no}_llm"
        rec_att = (
            replay_attempts[round_idx]
            if use_cache and round_idx < len(replay_attempts)
            else None
        )
        rec_raw_text = (rec_att or {}).get("raw_response") or ""
        rec_sql = (rec_att or {}).get("sql") or ""
        recorded_source = (
            "recorded_llm"
            if rec_raw_text.strip()
            else "recorded_sql"
            if rec_sql.strip()
            else ""
        )
        if recorded_source == "recorded_sql":
            llm_title = f"Attempt #{attempt_no}: Loading Saved SQL Candidate"
            running_detail = "Using a saved candidate from this offline preset."
        elif recorded_source == "recorded_llm":
            llm_title = f"Attempt #{attempt_no}: Replaying Recorded Model Response"
            running_detail = "Replaying a response recorded in the benchmark run."
        else:
            llm_title = (
                f"Attempt #{attempt_no}: Generating Initial Fast SQL Rewrite ({model})"
                if is_initial
                else f"Attempt #{attempt_no}: Counterexample-Guided Repair ({model})"
            )
            running_detail = (
                "Prompting LLM with consolidated DDL and EXPLAIN bottlenecks..."
                if is_initial
                else "Prompting LLM with minimal counterexample database & divergent outputs..."
            )
        emit(
            "step_update",
            {
                "id": step_llm_id,
                "attempt": attempt_no,
                "phase": "llm_generate",
                "title": llm_title,
                "status": "running",
                "detail": running_detail,
            },
        )
        t_llm = time.perf_counter()
        llm_res: Optional[Dict[str, Any]] = None
        if (
            use_cache
            and replay_attempts
            and round_idx < len(replay_attempts)
        ):
            rec_llm = rec_att.get("llm") or {}
            raw_txt = rec_raw_text or (f"```sql\n{rec_sql}\n```" if rec_sql else "")
            if raw_txt.strip():
                llm_res = {
                    "text": raw_txt,
                    "usage": rec_llm.get("usage") or {},
                    "latency_s": float(rec_llm.get("latency_s") or 0.0),
                    "finish_reason": rec_llm.get("finish_reason") or "STOP",
                    "cached": True,
                    "source": recorded_source,
                }

        if llm_res is None:
            # Live LLM call is allowed only with a key supplied for this request.
            # Re-create the client with the request key.
            llm_client = GeminiClient(api_key=explicit_api_key, cache_path=tmp_llm_cache_path)
            llm_client.api_key = explicit_api_key
            llm_client.cache = ReadThroughWriteTempLLMCache(
                use_cache=use_cache, tmp_cache_path=tmp_llm_cache_path
            )

            try:
                try:
                    llm_res = llm_client.generate(
                        prompt=prompt,
                        model=model,
                        thinking=thinking,
                        max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
                    )
                except Exception as inner_exc:
                    if thinking != "NONE" and "thinking" in str(inner_exc).lower():
                        llm_res = llm_client.generate(
                            prompt=prompt,
                            model=model,
                            thinking="NONE",
                            max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
                        )
                    else:
                        raise
            except Exception as exc:
                err_text = str(exc)
                # Do not silently fall back to a server or repository key.
                is_auth_error = "No Gemini API key" in err_text or "HTTP 401" in err_text or "API_KEY" in err_text.upper()
                if is_auth_error and explicit_api_key:
                    # User provided key but it's invalid
                    emit(
                        "step_update",
                        {
                            "id": step_llm_id,
                            "attempt": attempt_no,
                            "phase": "llm_generate",
                            "title": llm_title,
                            "status": "error",
                            "elapsed_ms": round((time.perf_counter() - t_llm) * 1000, 1),
                            "detail": "Your Gemini API key appears invalid. Please check and try again.",
                        },
                    )
                    emit("workflow_error", {"message": f"Gemini API error: {err_text}", "target": "api_key"})
                    return

                friendly_err = (
                    "A Gemini API key is required for custom queries."
                    if is_auth_error and not explicit_api_key
                    else f"LLM generation failed: {err_text}"
                )
                emit(
                    "step_update",
                    {
                        "id": step_llm_id,
                        "attempt": attempt_no,
                        "phase": "llm_generate",
                        "title": llm_title,
                        "status": "error",
                        "elapsed_ms": round((time.perf_counter() - t_llm) * 1000, 1),
                        "detail": friendly_err,
                    },
                )
                emit("workflow_error", {"message": friendly_err})
                return

            llm_res["source"] = "llm_cache" if llm_res.get("cached") else "live_api"

        llm_wall_ms = round((time.perf_counter() - t_llm) * 1000, 1)
        usage = llm_res.get("usage") or {}
        tok = int(usage.get("total_tokens", 0) or 0)
        response_source = str(llm_res.get("source") or "live_api")
        if response_source in ("llm_cache", "live_api"):
            total_tokens += tok
        if response_source == "llm_cache":
            total_cached_calls += 1
        elif response_source == "live_api":
            total_llm_calls += 1

        cand_sql, static_err = extract_sql(llm_res.get("text", ""))
        is_no_rewrite = bool(cand_sql and _norm_sql_compare(cand_sql) == _norm_sql_compare(base_sql))

        emit(
            "step_update",
            {
                "id": step_llm_id,
                "attempt": attempt_no,
                "phase": "llm_generate",
                "title": llm_title,
                "status": "done" if not static_err and not is_no_rewrite else "warning",
                "elapsed_ms": llm_wall_ms,
                "detail": (
                    "Saved SQL candidate (offline preset)"
                    if response_source == "recorded_sql"
                    else "Recorded model response (benchmark replay)"
                    if response_source == "recorded_llm"
                    else f"Cache hit · {tok:,} tokens"
                    if response_source == "llm_cache"
                    else f"Live Gemini API · {tok:,} tokens (thinking={thinking})"
                )
                + (f" · Static issue: {static_err}" if static_err else "")
                + (" · Identical to original query!" if is_no_rewrite else ""),
                "data": {
                    "candidate_sql": cand_sql or llm_res.get("text", ""),
                    "cached": response_source == "llm_cache",
                    "candidate_source": response_source,
                    "recorded_llm_latency_s": (
                        round(float(llm_res.get("latency_s", 0.0) or 0.0), 2)
                        if response_source == "recorded_llm"
                        else None
                    ),
                    "usage": usage if response_source in ("llm_cache", "live_api") else {},
                    "prompt": prompt if response_source in ("live_api", "llm_cache") else None,
                    "static_error": static_err,
                    "no_rewrite": is_no_rewrite,
                },
            },
        )

        if static_err or is_no_rewrite:
            suite_total = len(merged_base_suite)
            if static_err:
                base_fb = format_static_feedback(llm_res.get("text", ""), static_err)
                fail_reason = f"Static SQL validation failed: {static_err}"
            else:
                base_fb = (
                    "### Optimization rejected: No change detected\n"
                    "Your proposed SQL query is identical to the original slow query that needs optimization.\n"
                    "You MUST rewrite it cleanly (for example with CTEs, pre-aggregated subqueries, or separate LEFT JOINs) "
                    "while preserving its exact semantics on every table."
                )
                fail_reason = "Candidate SQL was identical to the slow query (no optimization rewrite)"

            feedback_text = (
                f"{base_fb}\n\n### Counterexamples from your previous rewrite attempt (fix ALL of these in your new rewrite):\n{last_semantic_feedback}"
                if last_semantic_feedback
                else base_fb
            )

            emit(
                "step_update",
                {
                    "id": f"attempt_{attempt_no}_lasso",
                    "attempt": attempt_no,
                    "phase": "lasso_verify",
                    "title": f"Attempt #{attempt_no}: Equivalence Check (0% matched)",
                    "status": "warning",
                    "elapsed_ms": 0.0,
                    "detail": f"0% matched · {fail_reason}",
                    "data": {
                        "status": "SKIPPED_STATIC_ERROR" if static_err else "SKIPPED_NO_REWRITE",
                        "skipped_reason": fail_reason,
                        "checked": suite_total,
                        "eq": 0,
                        "failed": suite_total if is_no_rewrite else 0,
                        "datasets_log": [],
                    },
                },
            )

            previous_sql = cand_sql or llm_res.get("text", "")
            attempts_summary.append(
                {
                    "attempt": attempt_no,
                    "status": "INVALID",
                    "matched": 0,
                    "total": suite_total,
                    "reason": fail_reason,
                    "sql": cand_sql or llm_res.get("text", ""),
                }
            )
            if round_idx < max_rounds:
                emit(
                    "step_update",
                    {
                        "id": f"attempt_{attempt_no}_feedback",
                        "attempt": attempt_no,
                        "phase": "build_feedback",
                        "title": f"Attempt #{attempt_no}: Generating Repair Feedback",
                        "status": "done",
                        "elapsed_ms": 0.2,
                        "detail": fail_reason,
                        "data": {"feedback": feedback_text},
                    },
                )
            continue

        assert cand_sql is not None

        # ---- Substep C: LASSO Multi-Dataset Verification (1-Way + Lazy 2-Way) ----
        step_lasso_id = f"attempt_{attempt_no}_lasso"
        emit(
            "step_update",
            {
                "id": step_lasso_id,
                "attempt": attempt_no,
                "phase": "lasso_verify",
                "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets ({'PGlite' if dialect == 'postgres' else 'SQLite'})",
                "status": "running",
                "detail": f"Executing candidate against {len(merged_base_suite)} reference datasets...",
            },
        )
        t_lasso = time.perf_counter()

        pred_lasso_sql = dequote_sql(cand_sql, dialect="postgres") if dialect == "postgres" else cand_sql
        base_exec_sql = base_lasso_sql
        pred_exec_sql = pred_lasso_sql
        if dialect == "sqlite":
            try:
                base_exec_sql = normalize_sql(base_lasso_sql, ddl_lasso, dialect="sqlite", mock_time=True, augment_order=True)
                pred_exec_sql = normalize_sql(pred_lasso_sql, ddl_lasso, dialect="sqlite", mock_time=True, augment_order=True)
            except Exception:
                pass

        seen_sigs: set[tuple[str, ...]] = set()
        distinct_fail_groups: set[tuple[str, str]] = set()
        feedback_cutoff_snapshot: Optional[Dict[str, Any]] = None

        base_cols, pred_cols = _get_query_column_names(dialect, ddl_lasso, base_exec_sql, pred_exec_sql)
        tested_datasets_log: List[Dict[str, Any]] = []
        progress_datasets_log: List[Dict[str, Any]] = []
        all_failures_for_prompt: List[Dict[str, Any]] = []
        eq_count = 0
        infra_err_count = 0
        verification_suite_error = False

        def run_suite_datasets(suite_list: List[Dataset], source_tag: str) -> None:
            nonlocal eq_count, infra_err_count, feedback_cutoff_snapshot
            total_in_phase = len(suite_list)
            for idx_in_suite, ds in enumerate(suite_list, 1):
                sig = tuple(sorted(ds.insert_statements or []))
                if sig in seen_sigs:
                    continue
                seen_sigs.add(sig)

                ds_idx = len(tested_datasets_log) + 1
                inserts_list = list(ds.insert_statements or [])
                ds_sql = "\n".join(inserts_list)
                parsed_tables = _parse_inserts_to_tables(inserts_list, dialect=dialect)
                row_count = sum(t["total_rows"] for t in parsed_tables) or len(inserts_list)

                try:
                    with open(os.devnull, "w") as devnull, contextlib.redirect_stdout(devnull):
                        res = execution_test(
                            schema=ddl_lasso,
                            dataset=ds_sql,
                            gold_sql=base_exec_sql,
                            prediction_sql=pred_exec_sql,
                            dialect=dialect,
                            allow_extra_columns_in_q2=False,
                            strict_column_ordering=True,
                            include_cex=False,
                        )
                except Exception as exc:
                    infra_err_count += 1
                    err_str = str(exc)
                    tested_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "description": ds.description or "",
                            "source": source_tag,
                            "status": "INFRA_ERROR",
                            "reason": err_str,
                            "error_message": err_str,
                            "kills_mutant": False,
                            "num_rows": row_count,
                            "total_rows": row_count,
                            "insert_sql": ds_sql,
                            "tables": parsed_tables,
                            "gold_result": {"columns": [], "rows": [], "total_rows": 0, "error": err_str},
                            "pred_result": {"columns": [], "rows": [], "total_rows": 0, "error": err_str},
                        }
                    )
                    progress_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "source": source_tag,
                            "status": "INFRA_ERROR",
                            "reason": err_str,
                            "kills_mutant": False,
                            "num_rows": row_count,
                        }
                    )
                    continue

                st = res.get("status", "")
                base_rows_raw = res.get("gold_sql_result")
                pred_rows_raw = res.get("prediction_sql_result")

                if st == "EQ_EXEC":
                    eq_count += 1
                    base_grid = _rows_to_grid(base_cols, base_rows_raw)
                    pred_grid = _rows_to_grid(pred_cols, pred_rows_raw if pred_rows_raw is not None else base_rows_raw)
                    tested_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "description": ds.description or "",
                            "source": source_tag,
                            "status": "EQ_EXEC",
                            "reason": "identical",
                            "error_message": None,
                            "kills_mutant": False,
                            "num_rows": row_count,
                            "total_rows": row_count,
                            "insert_sql": ds_sql,
                            "tables": parsed_tables,
                            "gold_result": base_grid,
                            "pred_result": pred_grid,
                        }
                    )
                    progress_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "source": source_tag,
                            "status": "EQ_EXEC",
                            "reason": None,
                            "kills_mutant": False,
                            "num_rows": row_count,
                        }
                    )
                elif st in ("ERROR_SCHEMA_LOADING", "ERROR_DATASET_LOADING"):
                    infra_err_count += 1
                    load_error = res.get("error_message") or res.get("reason") or st
                    tested_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "description": ds.description or "",
                            "source": source_tag,
                            "status": st,
                            "reason": load_error,
                            "error_message": load_error,
                            "kills_mutant": False,
                            "num_rows": row_count,
                            "total_rows": row_count,
                            "insert_sql": ds_sql,
                            "tables": parsed_tables,
                            "gold_result": {"columns": [], "rows": [], "total_rows": 0, "error": load_error},
                            "pred_result": {"columns": [], "rows": [], "total_rows": 0, "error": load_error},
                        }
                    )
                    progress_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "source": source_tag,
                            "status": st,
                            "reason": load_error,
                            "kills_mutant": False,
                            "num_rows": row_count,
                        }
                    )
                    continue
                else:
                    base_list = list(base_rows_raw or [])
                    pred_list = list(pred_rows_raw or [])
                    err_msg = res.get("error_message")
                    is_err_status = st.startswith("ERROR_")
                    base_grid = _rows_to_grid(base_cols, base_rows_raw, error=err_msg if (is_err_status and base_rows_raw is None) else None)
                    pred_grid = _rows_to_grid(pred_cols, pred_rows_raw, error=err_msg if (is_err_status and pred_rows_raw is None) else None)

                    fail_entry = {
                        "dataset_idx": ds_idx,
                        "source": source_tag,
                        "strategy_name": ds.strategy_name,
                        "tags": ds.tags or [],
                        "description": ds.description or "",
                        "insert_statements": inserts_list,
                        "status": st,
                        "reason": res.get("reason"),
                        "error_message": err_msg,
                        "base_sql_result": [[_serialize_val(v) for v in r] for r in base_list[:ROW_PREVIEW_LIMIT]],
                        "base_total_rows": len(base_list),
                        "prediction_sql_result": [[_serialize_val(v) for v in r] for r in pred_list[:ROW_PREVIEW_LIMIT]],
                        "prediction_total_rows": len(pred_list),
                    }
                    all_failures_for_prompt.append(fail_entry)
                    tested_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "description": ds.description or "",
                            "source": source_tag,
                            "status": st,
                            "reason": res.get("reason"),
                            "error_message": err_msg,
                            "kills_mutant": True,
                            "num_rows": row_count,
                            "total_rows": row_count,
                            "insert_sql": ds_sql,
                            "tables": parsed_tables,
                            "gold_result": base_grid,
                            "pred_result": pred_grid,
                        }
                    )
                    progress_datasets_log.append(
                        {
                            "idx": ds_idx,
                            "dataset_idx": ds_idx,
                            "strategy": ds.strategy_name,
                            "source": source_tag,
                            "status": st,
                            "reason": res.get("reason"),
                            "kills_mutant": True,
                            "num_rows": row_count,
                        }
                    )
                    distinct_fail_groups.add((res.get("reason") or st, ds.strategy_name))
                    if (
                        feedback_cutoff_snapshot is None
                        and MAX_FEEDBACK_FAILURES > 0
                        and len(distinct_fail_groups) >= MAX_FEEDBACK_FAILURES
                    ):
                        feedback_cutoff_snapshot = {
                            "datasets": eq_count + len(all_failures_for_prompt),
                            "eq": eq_count,
                            "failures": list(all_failures_for_prompt),
                        }

                # Stream periodic live progress updates every 5 datasets
                if idx_in_suite % 5 == 0 or idx_in_suite == total_in_phase:
                    emit(
                        "step_update",
                        {
                            "id": step_lasso_id,
                            "attempt": attempt_no,
                            "phase": "lasso_verify",
                            "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets ({'PGlite' if dialect == 'postgres' else 'SQLite'})",
                            "status": "running",
                            "detail": (
                                f"Checked {eq_count + len(all_failures_for_prompt)} executable dataset(s) ({source_tag}) · "
                                f"{eq_count} passed · {len(all_failures_for_prompt)} refuted"
                            ),
                            "data": {
                                "checked": eq_count + len(all_failures_for_prompt),
                                "attempted": len(tested_datasets_log),
                                "excluded_infra": infra_err_count,
                                "eq": eq_count,
                                "failed": len(all_failures_for_prompt),
                                "datasets_log": progress_datasets_log,
                            },
                        },
                    )

        if is_tableless and not has_schema_tables(pred_lasso_sql, ddl_lasso, dialect=dialect):
            res = execution_test(
                schema="",
                dataset="",
                gold_sql=base_exec_sql,
                prediction_sql=pred_exec_sql,
                dialect=dialect,
                allow_extra_columns_in_q2=False,
                strict_column_ordering=True,
                include_cex=False,
            )
            base_rows_raw = res.get("gold_sql_result")
            pred_rows_raw = res.get("prediction_sql_result")
            base_grid = _rows_to_grid(base_cols, base_rows_raw)
            pred_grid = _rows_to_grid(pred_cols, pred_rows_raw, error=res.get("error_message"))
            if res.get("status") == "EQ_EXEC":
                eq_count = 1
                tested_datasets_log.append(
                    {
                        "idx": 1,
                        "dataset_idx": 1,
                        "strategy": "TablelessExecution",
                        "description": "Direct evaluation for query without base-table references.",
                        "source": "1-way",
                        "status": "EQ_EXEC",
                        "reason": "identical",
                        "error_message": None,
                        "kills_mutant": False,
                        "num_rows": 0,
                        "total_rows": 0,
                        "insert_sql": "",
                        "tables": [],
                        "gold_result": base_grid,
                        "pred_result": pred_grid,
                    }
                )
            else:
                all_failures_for_prompt.append(
                    {
                        "dataset_idx": 1,
                        "source": "1-way",
                        "strategy_name": "TablelessExecution",
                        "tags": ["tableless"],
                        "description": "Direct evaluation for table-less query.",
                        "insert_statements": [],
                        "status": res.get("status"),
                        "reason": res.get("reason"),
                        "error_message": res.get("error_message"),
                        "base_sql_result": [[_serialize_val(v) for v in r] for r in list(base_rows_raw or [])[:ROW_PREVIEW_LIMIT]],
                        "base_total_rows": len(base_rows_raw or []),
                        "prediction_sql_result": [[_serialize_val(v) for v in r] for r in list(pred_rows_raw or [])[:ROW_PREVIEW_LIMIT]],
                        "prediction_total_rows": len(pred_rows_raw or []),
                    }
                )
                tested_datasets_log.append(
                    {
                        "idx": 1,
                        "dataset_idx": 1,
                        "strategy": "TablelessExecution",
                        "description": "Direct evaluation for query without base-table references.",
                        "source": "1-way",
                        "status": res.get("status"),
                        "reason": res.get("reason"),
                        "error_message": res.get("error_message"),
                        "kills_mutant": True,
                        "num_rows": 0,
                        "total_rows": 0,
                        "insert_sql": "",
                        "tables": [],
                        "gold_result": base_grid,
                        "pred_result": pred_grid,
                    }
                )
        else:
            run_suite_datasets(merged_base_suite, "1-way (Slow Query)")

            # Lazy 2-Way LASSO-CC: synthesize datasets from Candidate SQL if 1-way passed!
            if not all_failures_for_prompt:
                emit(
                    "step_update",
                    {
                        "id": step_lasso_id,
                        "attempt": attempt_no,
                        "phase": "lasso_verify",
                        "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets ({'PGlite' if dialect == 'postgres' else 'SQLite'})",
                        "status": "running",
                        "detail": (
                            f"1-way passed ({eq_count}/{eq_count})! Synthesizing 2-way datasets from Candidate SQL (LASSO-CC)..."
                        ),
                    },
                )
                pred_suite_raw, pred_suite_err, _ = _load_or_generate_lasso_suite(
                    db_id, ddl_lasso, pred_lasso_sql, dialect=dialect, use_cache=use_cache
                )
                merged_pred_suite = merge_datasets(pred_suite_raw, drop_empty=True)
                if pred_suite_err or not merged_pred_suite:
                    verification_suite_error = True
                    infra_err_count += 1
                    progress_datasets_log.append(
                        {
                            "idx": len(progress_datasets_log) + 1,
                            "dataset_idx": len(progress_datasets_log) + 1,
                            "strategy": "LASSO-CC suite generation",
                            "source": "2-way (Candidate Query)",
                            "status": "INFRA_ERROR",
                            "reason": pred_suite_err or "LASSO generated no non-empty candidate datasets.",
                            "kills_mutant": False,
                            "num_rows": 0,
                        }
                    )
                run_suite_datasets(merged_pred_suite, "2-way (Candidate Query)")

        lasso_ms = round((time.perf_counter() - t_lasso) * 1000, 1)

        usable_dataset_count = eq_count + len(all_failures_for_prompt)
        if infra_err_count > 0 and usable_dataset_count == 0:
            detail = (
                f"LASSO verification stopped: all {infra_err_count} generated dataset(s) "
                "could not be loaded or executed. No candidate is considered verified."
            )
            emit(
                "step_update",
                {
                    "id": step_lasso_id,
                    "attempt": attempt_no,
                    "phase": "lasso_verify",
                    "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets",
                    "status": "error",
                    "elapsed_ms": lasso_ms,
                    "detail": detail,
                    "data": {
                        "status": "INFRA_ERROR",
                        "checked": usable_dataset_count,
                        "attempted": len(tested_datasets_log),
                        "eq": eq_count,
                        "failed": 0,
                        "infra_errors": infra_err_count,
                        "datasets_log": tested_datasets_log,
                    },
                },
            )
            emit("workflow_error", {"message": detail, "target": "lasso_verify"})
            return
        if infra_err_count > 0:
            emit(
                "step_update",
                {
                    "id": step_lasso_id,
                    "attempt": attempt_no,
                    "phase": "lasso_verify",
                    "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets",
                    "status": "warning",
                    "elapsed_ms": lasso_ms,
                    "detail": (
                        f"Excluded {infra_err_count} dataset(s) that could not be loaded or executed; "
                        f"continued with {usable_dataset_count} usable dataset(s)."
                    ),
                    "data": {
                        "status": "PARTIAL_INFRA_ERROR",
                        "checked": usable_dataset_count,
                        "attempted": len(tested_datasets_log),
                        "usable": usable_dataset_count,
                        "infra_errors": infra_err_count,
                        "datasets_log": tested_datasets_log,
                    },
                },
            )

        if all_failures_for_prompt:
            # Caught a semantic bug!
            if attempt_no == 1:
                attempt1_candidate_sql = cand_sql

            # Enrich top counterexample(s) with populated table grids + column-labeled outputs
            ranked_failures = sorted(
                all_failures_for_prompt,
                key=lambda f: (
                    0 if (f.get("base_sql_result") or f.get("prediction_sql_result")) else 1,
                    len(f.get("insert_statements") or []),
                ),
            )
            primary_cex = dict(ranked_failures[0])
            cex_grid_info = _inspect_counterexample_tables(
                dialect=dialect,
                ddl_lasso=ddl_lasso,
                dataset_sql="\n".join(primary_cex.get("insert_statements") or []),
                base_sql=base_exec_sql,
                pred_sql=pred_exec_sql,
            )
            primary_cex["insert_sql"] = "\n".join(primary_cex.get("insert_statements") or [])
            primary_cex["tables"] = cex_grid_info["tables"]
            primary_cex["base_result_table"] = cex_grid_info["base_result_table"]
            primary_cex["pred_result_table"] = cex_grid_info["pred_result_table"]

            emit(
                "step_update",
                {
                    "id": step_lasso_id,
                    "attempt": attempt_no,
                    "phase": "lasso_verify",
                    "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets ({'PGlite' if dialect == 'postgres' else 'SQLite'})",
                    "status": "refuted",
                    "elapsed_ms": lasso_ms,
                    "detail": (
                        f"REFUTED in {lasso_ms} ms! {len(all_failures_for_prompt)} of {usable_dataset_count} "
                        f"datasets exposed a semantic bug (Primary kill: {primary_cex['strategy_name']})"
                    ),
                    "data": {
                        "status": "REFUTED",
                        "checked": usable_dataset_count,
                        "attempted": len(tested_datasets_log),
                        "eq": eq_count,
                        "failed": len(all_failures_for_prompt),
                        "primary_cex": primary_cex,
                        "datasets_log": tested_datasets_log,
                    },
                },
            )

            full_lasso_payload = {
                "datasets": eq_count + len(all_failures_for_prompt),
                "eq": eq_count,
                "failures": all_failures_for_prompt,
            }
            if use_effi_exact_cache:
                feedback_text = format_lasso_feedback(feedback_cutoff_snapshot or full_lasso_payload)
            else:
                feedback_text = format_lasso_feedback(
                    full_lasso_payload,
                    max_examples=max(len(all_failures_for_prompt), 1),
                )
            last_semantic_feedback = feedback_text
            previous_sql = cand_sql
            attempts_summary.append(
                {
                    "attempt": attempt_no,
                    "status": "REFUTED_LASSO",
                    "matched": eq_count,
                    "total": usable_dataset_count,
                    "excluded_infra": infra_err_count,
                    "reason": primary_cex["strategy_name"],
                    "sql": cand_sql,
                    "killing_strategy": primary_cex["strategy_name"],
                }
            )

            if round_idx < max_rounds:
                score_pct = _fmt_pct(eq_count, usable_dataset_count)
                next_candidate_is_recorded = round_idx + 1 < len(replay_attempts)
                emit(
                    "step_update",
                    {
                        "id": f"attempt_{attempt_no}_feedback",
                        "attempt": attempt_no,
                        "phase": "build_feedback",
                        "title": f"Attempt #{attempt_no}: Building Counterexample Feedback",
                        "status": "done",
                        "elapsed_ms": 0.6,
                        "detail": (
                            f"Packaged {len(all_failures_for_prompt)} failing micro-database(s) "
                            f"({score_pct} matched); "
                            + (
                                "the next candidate is replayed from this preset."
                                if next_candidate_is_recorded
                                else f"feedback is ready for live Attempt #{attempt_no + 1}."
                            )
                        ),
                        "data": {
                            "feedback": feedback_text,
                            "killing_strategy": primary_cex["strategy_name"],
                            "num_inserts": len(primary_cex.get("insert_statements") or []),
                            "failed_count": len(all_failures_for_prompt),
                            "eq": eq_count,
                            "checked": usable_dataset_count,
                            "attempted": len(tested_datasets_log),
                            "excluded_infra": infra_err_count,
                        },
                    },
                )
            continue

        # Verify against executable LASSO datasets; unusable generated rows are excluded above.
        # Dataset load/execution failures are excluded from the score. The
        # candidate can pass when every executable dataset agrees, but a
        # missing candidate suite is still incomplete verification.
        if eq_count > 0 and not all_failures_for_prompt and not verification_suite_error:
            verified_sql = cand_sql
            attempts_summary.append(
                {
                    "attempt": attempt_no,
                    "status": "VERIFIED",
                    "matched": eq_count,
                    "total": usable_dataset_count,
                    "excluded_infra": infra_err_count,
                    "sql": cand_sql,
                }
            )
            emit(
                "step_update",
                {
                    "id": step_lasso_id,
                    "attempt": attempt_no,
                    "phase": "lasso_verify",
                    "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets ({'PGlite' if dialect == 'postgres' else 'SQLite'})",
                    "status": "done",
                    "elapsed_ms": lasso_ms,
                    "detail": (
                        f"VERIFIED in {lasso_ms} ms: all {eq_count} executable 1-way & 2-way adversarial datasets matched"
                        + (f"; excluded {infra_err_count} dataset(s) that could not be loaded or executed." if infra_err_count else ".")
                    ),
                    "data": {
                        "status": "VERIFIED",
                        "checked": usable_dataset_count,
                        "eq": eq_count,
                        "failed": 0,
                        "excluded_infra": infra_err_count,
                        "datasets_log": tested_datasets_log,
                    },
                },
            )
            break

        # Unverified fallback
        attempts_summary.append(
            {
                "attempt": attempt_no,
                "status": "INFRA_ERROR",
                "matched": eq_count,
                "total": usable_dataset_count,
                "excluded_infra": infra_err_count,
                "sql": cand_sql,
            }
        )
        emit(
            "step_update",
            {
                "id": step_lasso_id,
                "attempt": attempt_no,
                "phase": "lasso_verify",
                "title": f"Attempt #{attempt_no}: Verifying Across Synthesized LASSO Datasets",
                "status": "warning",
                "elapsed_ms": lasso_ms,
                "detail": "Could not execute synthesized datasets cleanly on this schema.",
                "data": {"status": "INFRA_ERROR", "datasets_log": tested_datasets_log},
            },
        )
        break

    # ------------------------------------------------------------------
    # FINAL STEP: Warm-Cache Execution Timing (`EXPLAIN ANALYZE`)
    # ------------------------------------------------------------------
    timing_summary: Optional[Dict[str, Any]] = None
    if verified_sql and is_live_pg and run_timing:
        step_time_id = "step_benchmark_timing"
        emit(
            "step_update",
            {
                "id": step_time_id,
                "phase": "benchmark_timing",
                "title": f"Final Step: Benchmarking Warm-Cache Speedup on PostgreSQL 16 ({db_id})",
                "status": "running",
                "detail": "Running one warm-up and five interleaved EXPLAIN (ANALYZE, FORMAT JSON) measurements per query...",
            },
        )
        t_bench = time.perf_counter()
        queries_to_time: Dict[str, str] = {
            "base": base_sql,
            "verified": verified_sql,
        }
        if human_gold_sql and human_gold_sql.strip():
            queries_to_time["human_gold"] = human_gold_sql
        if attempt1_candidate_sql and _norm_sql_compare(attempt1_candidate_sql) != _norm_sql_compare(verified_sql):
            queries_to_time["candidate"] = attempt1_candidate_sql

        raw_timing = time_queries(db_id, queries_to_time, n_runs=5, timeout_ms=60000)
        bench_wall_ms = round((time.perf_counter() - t_bench) * 1000, 1)

        base_med = (raw_timing.get("base") or {}).get("median_ms")
        ver_med = (raw_timing.get("verified") or {}).get("median_ms")
        gold_med = (raw_timing.get("human_gold") or {}).get("median_ms")
        candidate_med = (raw_timing.get("candidate") or {}).get("median_ms")

        speedup_vs_base = round(base_med / ver_med, 2) if (base_med and ver_med and ver_med > 0) else None
        speedup_vs_gold = round(gold_med / ver_med, 2) if (gold_med and ver_med and ver_med > 0) else None

        timing_summary = {
            "base_ms": round(base_med, 3) if base_med is not None else None,
            "verified_ms": round(ver_med, 3) if ver_med is not None else None,
            "human_gold_ms": round(gold_med, 3) if gold_med is not None else None,
            "candidate_ms": round(candidate_med, 3) if candidate_med is not None else None,
            "speedup_vs_base": speedup_vs_base,
            "candidate_speedup_vs_base": round(base_med / candidate_med, 2)
            if (base_med and candidate_med and candidate_med > 0)
            else None,
            "speedup_vs_gold": speedup_vs_gold,
            "base_plan_text": format_plan((raw_timing.get("base") or {}).get("plan")),
            "verified_plan_text": format_plan((raw_timing.get("verified") or {}).get("plan")),
            "error": (raw_timing.get("verified") or {}).get("error") or (raw_timing.get("base") or {}).get("error"),
        }

        emit(
            "step_update",
            {
                "id": step_time_id,
                "phase": "benchmark_timing",
                "title": f"Final Step: Benchmarking Warm-Cache Speedup on PostgreSQL 16 ({db_id})",
                "status": "done" if speedup_vs_base is not None else "warning",
                "elapsed_ms": bench_wall_ms,
                "detail": (
                    f"{speedup_vs_base}x Speedup ({timing_summary['base_ms']} ms -> {timing_summary['verified_ms']} ms)"
                    if speedup_vs_base is not None
                    else f"Timing notice: {timing_summary.get('error') or 'unavailable'}"
                ),
                "data": timing_summary,
            },
        )

    total_wall_ms = round((time.perf_counter() - t_workflow_start) * 1000, 1)
    soundness_gate_triggered = verified_sql is None
    final_out_sql = verified_sql or base_sql

    live_tables: Dict[str, Dict[str, Any]] = {
        "base_result_table": {"columns": [], "rows": [], "total_rows": 0, "error": None},
        "final_result_table": {"columns": [], "rows": [], "total_rows": 0, "error": None},
    }
    if is_live_pg:
        live_tables = _fetch_live_result_comparison(db_id, base_sql, final_out_sql)

    emit(
        "workflow_complete",
        {
            "verdict": "VERIFIED_OPTIMIZED" if verified_sql else "SOUNDNESS_GATE_FALLBACK",
            "final_sql": final_out_sql,
            "verified_rewrite_sql": verified_sql,
            "base_sql": base_sql,
            "human_gold_sql": human_gold_sql,
            "attempt1_candidate_sql": attempt1_candidate_sql,
            "base_result_table": live_tables["base_result_table"],
            "final_result_table": live_tables["final_result_table"],
            "attempts_used": len(attempts_summary),
            "attempts": [
                {
                    "attempt": a.get("attempt"),
                    "status": a.get("status"),
                    "matched": a.get("matched", 0),
                    "total": a.get("total", 0),
                    "killing_strategy": a.get("killing_strategy"),
                }
                for a in attempts_summary
            ],
            "soundness_gate_triggered": soundness_gate_triggered,
            "timing": timing_summary,
            "total_wall_ms": total_wall_ms,
            "total_tokens": total_tokens,
            "live_llm_calls": total_llm_calls,
            "cached_llm_calls": total_cached_calls,
            "db": db_id,
            "dialect": dialect,
            "live_pg": is_live_pg,
        },
    )
