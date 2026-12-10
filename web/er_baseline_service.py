"""
Equivalence Refutation Baseline Timing Service
==============================================
Executes baseline SQL equivalence refutation tools on a single (schema, gold_sql,
prediction_sql) query pair and reports ONLY execution timing metadata for the
demo website's Equivalence Refutation comparison bar chart.

Tools run strictly sequentially (one at a time), and every reported duration is
measured externally by the parent process: from the worker's `tool_start` marker
(after interpreter startup and imports) to its `tool_end` marker (before any
execution-test verification). Counterexample-to-SQL (INSERT) conversion is inside
the timed region, matching LASSO, whose generator also emits its datasets as SQL.
XData reports the sum of its generation segments. Process/import overhead and
execution testing are therefore excluded, matching LASSO's in-process timing more
fairly.

Supported baseline tools (matching `experiments/` evaluators):
  - `gemini-er`  : LLM-based Equivalence Refutation (`experiments/evaluate_llm_er.py`).
                   Requires a user-supplied Gemini API key; skipped if omitted.
  - `sqlwitness` : SQLWitness (`experiments/evaluate_sqlwitness.py`)
  - `parseval`   : ParSEval (`experiments/evaluate_parseval.py`)
  - `polygon`    : Polygon (`experiments/evaluate_polygon.py`)
  - `spotit`     : SpotIT+ / VeriEQL (`experiments/evaluate_spotit.py`)
  - `xdata`      : XData-DataGen (`experiments/evaluate_xdata.py`)
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import logging
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

LOGGER = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent
REPO_DIR = WEB_DIR.parent
EXPERIMENTS_DIR = Path(
    os.environ.get("EXPERIMENTS_DIR", str(REPO_DIR / "experiments"))
).resolve()

WORKER_JSON_PREFIX = "LASSO_BASELINE_JSON:"
# Timing boundary markers are written by workers and timestamped by the parent,
# so every reported baseline time is measured externally from this process.
WORKER_MARKER_PREFIX = "@@ER_TOOL_TIME@@"
DEFAULT_BASELINE_TIMEOUT_SEC = float(os.environ.get("ER_BASELINE_TIMEOUT_SEC", "30.0"))
XDATA_SCRATCH_DB = "xdata_demo_scratch"

BASELINE_TOOL_SPECS: List[Dict[str, Any]] = [
    {
        "id": "sqlwitness",
        "label": "SQLWitness",
        "color": "#dc2626",
        "requires_api_key": False,
    },
    {
        "id": "polygon",
        "label": "Polygon",
        "color": "#7c3aed",
        "requires_api_key": False,
    },
    {
        "id": "xdata",
        "label": "XData",
        "color": "#0d9488",
        "requires_api_key": False,
    },
    {
        "id": "parseval",
        "label": "ParSEval",
        "color": "#ea580c",
        "requires_api_key": False,
    },
    {
        "id": "spotit",
        "label": "SpotIT",
        "color": "#c026d3",
        "requires_api_key": False,
    },
    {
        "id": "gemini-er",
        "label": "Gemini-ER",
        "color": "#22c55e",
        "requires_api_key": True,
    },
]

BASELINE_TOOL_BY_ID: Dict[str, Dict[str, Any]] = {
    spec["id"]: spec for spec in BASELINE_TOOL_SPECS
}

_XDATA_DB_LOCK = threading.Lock()
_GEMINI_MODEL_CACHE_LOCK = threading.Lock()
_GEMINI_MODEL_BY_KEY_HASH: Dict[str, Tuple[str, Optional[str]]] = {}

_EXCLUDED_GEMINI_KEYWORDS = (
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
)


def _find_venv_python(venv_name: str) -> str:
    candidates = [
        EXPERIMENTS_DIR / "originals" / venv_name / "bin" / "python",
        EXPERIMENTS_DIR / venv_name / "bin" / "python",
        REPO_DIR / "venv" / "bin" / "python",
        REPO_DIR / ".venv" / "bin" / "python",
    ]
    for cand in candidates:
        if cand.is_file() and os.access(str(cand), os.X_OK):
            return str(cand)
    return sys.executable


def _find_z3_binary() -> str:
    found = shutil.which("z3")
    if found:
        return found
    for cand in (
        Path.home() / ".local" / "bin" / "z3",
        REPO_DIR / "venv" / "bin" / "z3",
        REPO_DIR / ".venv" / "bin" / "z3",
        Path("/usr/local/bin/z3"),
        Path("/usr/bin/z3"),
    ):
        if cand.is_file() and os.access(str(cand), os.X_OK):
            return str(cand)
    return "z3"


def _check_tool_available(tool_id: str) -> bool:
    if tool_id == "gemini-er":
        return True
    if tool_id == "sqlwitness":
        return (EXPERIMENTS_DIR / "originals" / "SQLWitness").is_dir() or (
            EXPERIMENTS_DIR / "SQLWitness"
        ).is_dir()
    if tool_id == "parseval":
        return (EXPERIMENTS_DIR / "originals" / "ParSEval").is_dir() or (
            EXPERIMENTS_DIR / "ParSEval"
        ).is_dir()
    if tool_id == "polygon":
        return (REPO_DIR / "polygon").is_dir() or (
            EXPERIMENTS_DIR / "originals" / "polygon-artifact-evaluation-extracted"
        ).is_dir()
    if tool_id == "spotit":
        return (EXPERIMENTS_DIR / "originals" / "SpotIt-plus").is_dir() or (
            EXPERIMENTS_DIR / "SpotIt-plus"
        ).is_dir()
    if tool_id == "xdata":
        has_dir = (EXPERIMENTS_DIR / "originals" / "XData-DataGen").is_dir() or (
            EXPERIMENTS_DIR / "XData-DataGen"
        ).is_dir()
        return has_dir and shutil.which("java") is not None
    return False


def get_er_tools_metadata() -> Dict[str, Any]:
    """Return structured metadata for LASSO, LASSO-CC, and all Equivalence Refutation baselines."""
    tools = [
        {
            "id": "lasso",
            "label": "LASSO",
            "color": "#3b82f6",
            "requires_api_key": False,
            "available": True,
            "is_primary": True,
        },
        {
            "id": "lasso_cc",
            "label": "LASSO-CC",
            "color": "#1e40af",
            "requires_api_key": False,
            "available": True,
            "is_primary": True,
        },
    ]
    for spec in BASELINE_TOOL_SPECS:
        tools.append(
            {
                **spec,
                "available": _check_tool_available(spec["id"]),
                "is_primary": False,
            }
        )
    return {
        "tools": tools,
        "default_timeout_sec": DEFAULT_BASELINE_TIMEOUT_SEC,
    }


def _format_timing_result(
    tool_id: str,
    status: str,
    time_sec: Optional[float] = None,
    verdict: Optional[str] = None,
    is_neq: bool = False,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    spec = BASELINE_TOOL_BY_ID.get(
        tool_id,
        {"id": tool_id, "label": tool_id, "color": "#64748b", "requires_api_key": False},
    )
    rounded_sec = round(float(time_sec), 4) if time_sec is not None else None
    elapsed_ms = round(float(time_sec) * 1000.0, 1) if time_sec is not None else None
    eff_verdict = verdict or ("TIMEOUT" if status == "timeout" else ("SKIPPED" if status == "skipped" else ("TOOL_ERROR" if status == "error" else None)))
    eff_is_neq = bool(is_neq or (eff_verdict and str(eff_verdict).startswith("NEQ")))
    return {
        "tool": spec["id"],
        "label": spec["label"],
        "color": spec["color"],
        "status": status,
        "verdict": eff_verdict,
        "is_neq": eff_is_neq,
        "time_sec": rounded_sec,
        "elapsed_ms": elapsed_ms,
        "reason": reason,
    }


def _emit_worker_marker(kind: str) -> None:
    """Emit a timing boundary marker that the parent timestamps externally."""
    try:
        sys.stdout.write(f"{WORKER_MARKER_PREFIX}{kind}\n")
        sys.stdout.flush()
    except Exception:
        pass


def _elapsed_from_markers(
    t_start: float, markers: List[Tuple[str, float]]
) -> Optional[float]:
    """
    Derive the externally observed tool duration from parent-side timestamps.

    - `tool_start` / `tool_end`: one-shot tools. When `tool_start` is present,
      process startup and module imports are excluded and timing begins at the
      point the tool's own schema/preprocessing work starts.
    - `gen_start` / `gen_end`: multi-phase tools (XData); only generation
      segments are summed, so execution-testing gaps are excluded.
    """
    if not markers:
        return None

    tool_start_ts: Optional[float] = None
    for kind, ts in markers:
        if kind == "tool_start":
            tool_start_ts = ts
            break
    base_start = tool_start_ts if tool_start_ts is not None else t_start

    for kind, ts in markers:
        if kind == "tool_end":
            return max(0.0, ts - base_start)

    total = 0.0
    seg_start = base_start
    saw_end = False
    for kind, ts in markers:
        if kind == "gen_start":
            if saw_end:
                seg_start = ts
        elif kind == "gen_end":
            total += max(0.0, ts - seg_start)
            saw_end = True
            seg_start = ts
    return total if saw_end else None


def _normalize_query_pair(
    schema_ddl: str,
    gold_sql: str,
    pred_sql: str,
) -> Tuple[str, str]:
    """Normalize (gold_sql, pred_sql) once for SQLite execution-test verification."""
    for p in (str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    norm_gold = gold_sql
    norm_pred = pred_sql
    try:
        qnorm_mod = importlib.import_module("query_normalizer")
        try:
            norm_gold = qnorm_mod.normalize_sql(
                gold_sql, schema_ddl, dialect="sqlite", mock_time=True, augment_order=True
            )
        except Exception:
            norm_gold = gold_sql
        try:
            norm_pred = qnorm_mod.normalize_sql(
                pred_sql, schema_ddl, dialect="sqlite", mock_time=True, augment_order=True
            )
        except Exception:
            norm_pred = pred_sql
    except Exception:
        pass
    return norm_gold, norm_pred


def _verify_dataset_neq(
    schema_ddl: str,
    dataset_sql: str,
    gold_sql: str,
    pred_sql: str,
    already_normalized: bool = False,
) -> Tuple[str, bool]:
    """
    Validate a candidate counterexample dataset via SQLite `execution_test`.
    Called strictly OUTSIDE tool timers so execution testing time is never included.
    Returns `(extest_status, is_confirmed_neq)`.
    """
    if not dataset_sql or not dataset_sql.strip():
        return ("NO_DATASET", False)

    for p in (str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    exec_mod = importlib.import_module("execution_tester")
    if already_normalized:
        norm_gold, norm_pred = gold_sql, pred_sql
    else:
        norm_gold, norm_pred = _normalize_query_pair(schema_ddl, gold_sql, pred_sql)

    try:
        with open(os.devnull, "w") as devnull, contextlib.redirect_stdout(devnull):
            cmp_res = exec_mod.execution_test(
                schema=schema_ddl,
                dataset=dataset_sql,
                gold_sql=norm_gold,
                prediction_sql=norm_pred,
                dialect="sqlite",
            )
        st = str(cmp_res.get("status") or "UNKNOWN").strip()
        return (st, st.startswith("NEQ"))
    except Exception:
        return ("ERROR_QUERY_EXECUTION", False)


# ============================================================================
# Gemini-ER Evaluation (Strictly User-Supplied API Key Only; Never Hardcoded)
# ============================================================================


def _generate_neq_prompt(schema_ddl: str, gold_sql: str, pred_sql: str) -> str:
    return f"""You are an expert in database systems, relational algebra, and SQL query equivalence refutation.
Your objective is to determine if Query 1 and Query 2 are equivalent, or to construct a minimal test database instance (SQL INSERT statements) that PROVES the two SQL queries below are NON-EQUIVALENT.

Database Schema (DDL):
```sql
{schema_ddl.strip()}
```

Query 1 (Gold / Reference Query):
```sql
{gold_sql.strip()}
```

Query 2 (Candidate / Prediction Query):
```sql
{pred_sql.strip()}
```

Objective:
- If the two queries are truly equivalent under the given database schema and relational semantics (meaning they produce identical result sets on all valid database states), output EQUIVALENT directly. Do not spend thinking time or generate test data if they are equivalent.
- Otherwise, synthesize database test data (a set of SQL INSERT statements) such that executing Query 1 and Query 2 on this generated database produces DIFFERENT result sets, thereby proving they are not equivalent (NEQ).

Requirements:
1. If the queries are truly equivalent, output ONLY the single word:
EQUIVALENT
Do NOT generate SQL INSERT statements, and do NOT include explanations.
2. If non-equivalent, generate valid SQL INSERT statements adhering strictly to the schema (respect data types, column types, PRIMARY KEY uniqueness, and FOREIGN KEY references—always insert referenced parent rows before child rows).
3. Keep the dataset minimal (only the necessary rows to demonstrate the divergence).
4. Use valid SQLite-compatible INSERT INTO statements: INSERT INTO tablename (col1, col2) VALUES (val1, val2);
5. Return ONLY executable SQL INSERT statements inside a ```sql ... ``` code block if non-equivalent, or `EQUIVALENT` if equivalent. Do NOT include any explanations, markdown outside the code block, or conversational text.
"""


def _parse_sql_inserts_from_llm(text: str) -> str:
    fence_match = re.search(r"```(?:sql)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    sql_content = fence_match.group(1) if fence_match else text
    valid_lines: List[str] = []
    for line in sql_content.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if (
            stripped.upper().startswith("INSERT")
            or stripped.startswith("--")
            or stripped.startswith("/*")
        ):
            valid_lines.append(stripped)
        elif valid_lines and not valid_lines[-1].endswith(";"):
            valid_lines.append(stripped)
    return "\n".join(valid_lines)


def _parse_is_equivalent(text: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return False
    fence_match = re.search(r"```(?:[a-zA-Z0-9_-]+)?\s*(.*?)\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return cleaned.upper().startswith("EQUIVALENT")


def _extract_candidate_text(res_obj: Dict[str, Any]) -> str:
    candidates = res_obj.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    non_thought = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
    if non_thought:
        return "\n".join(non_thought)
    return "\n".join(p.get("text", "") for p in parts if p.get("text"))


def _resolve_gemini_model_for_key(api_key: str) -> Tuple[str, Optional[str]]:
    """
    Discover an available Gemini model for the supplied key outside of timing.
    Caches only by SHA-256 hash of the key (never stores the raw key).
    """
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    with _GEMINI_MODEL_CACHE_LOCK:
        cached = _GEMINI_MODEL_BY_KEY_HASH.get(key_hash)
    if cached is not None:
        return cached

    preferred_order = [
        ("gemini-4-argon", "MEDIUM"),
        ("gemini-3.8-flash", "MEDIUM"),
        ("gemini-3.5-flash", "MEDIUM"),
        ("gemini-2.5-flash", None),
        ("gemini-3.1-flash-lite", None),
        ("gemini-2.5-flash-lite", None),
    ]

    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=200&key={api_key}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.load(resp)
        available_ids = set()
        fallback_flash: Optional[str] = None
        for m in payload.get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(m.get("name") or "")
            mid = raw_name.split("/")[-1] if "/" in raw_name else raw_name
            lid = mid.lower()
            if not lid.startswith("gemini-") or any(bad in lid for bad in _EXCLUDED_GEMINI_KEYWORDS):
                continue
            available_ids.add(mid)
            if fallback_flash is None and "flash" in lid:
                fallback_flash = mid

        chosen: Optional[Tuple[str, Optional[str]]] = None
        for cand_model, cand_thinking in preferred_order:
            if cand_model in available_ids:
                chosen = (cand_model, cand_thinking)
                break
        if chosen is None and fallback_flash:
            chosen = (fallback_flash, None)
        if chosen is None and available_ids:
            chosen = (sorted(available_ids)[0], None)
        if chosen is not None:
            with _GEMINI_MODEL_CACHE_LOCK:
                _GEMINI_MODEL_BY_KEY_HASH[key_hash] = chosen
            return chosen
    except urllib.error.HTTPError as http_err:
        if http_err.code in (400, 401, 403):
            body = http_err.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Invalid Gemini API key (HTTP {http_err.code}): {body[:240]}") from http_err
    except Exception:
        pass

    return ("gemini-2.5-flash", None)


def _call_gemini_generate(
    prompt: str,
    api_key: str,
    model_id: str,
    thinking_level: Optional[str],
    timeout_s: float,
) -> Tuple[str, float]:
    model_path = model_id if model_id.startswith("models/") else f"models/{model_id}"
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:generateContent?key={api_key}"

    def _do_post(use_thinking: Optional[str]) -> Tuple[str, float]:
        gen_cfg: Dict[str, Any] = {"temperature": 0.0}
        if use_thinking:
            gen_cfg["thinkingConfig"] = {"thinkingLevel": use_thinking}
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        headers = {
            "Content-Type": "application/json",
            "X-Server-Timeout": str(max(1, int(math.ceil(timeout_s)))),
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        t_start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=timeout_s + 3.0) as resp:
            raw_body = resp.read().decode("utf-8")
            elapsed = time.perf_counter() - t_start
            data = json.loads(raw_body)
            return _extract_candidate_text(data), elapsed

    try:
        return _do_post(thinking_level)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        if thinking_level and exc.code == 400 and "thinking" in err_body.lower():
            return _do_post(None)
        if exc.code in (408, 504) or "DEADLINE_EXCEEDED" in err_body:
            raise TimeoutError(f"Timeout after {timeout_s:.0f}s") from exc
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {err_body[:240]}") from exc
    except (socket.timeout, TimeoutError) as exc:
        raise TimeoutError(f"Timeout after {timeout_s:.0f}s") from exc


def run_gemini_er_timing(
    schema_ddl: str,
    gold_sql: str,
    pred_sql: str,
    api_key: Optional[str],
    timeout_s: float = DEFAULT_BASELINE_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """
    Run Gemini-ER strictly using the request-supplied API key.
    If no API key is provided, skips cleanly without reading server env vars.
    """
    clean_key = (api_key or "").strip()
    if not clean_key:
        return _format_timing_result(
            "gemini-er",
            status="skipped",
            time_sec=None,
            reason="Skipped (no Gemini API key provided)",
        )

    try:
        model_id, thinking_lvl = _resolve_gemini_model_for_key(clean_key)
    except Exception as exc:
        return _format_timing_result("gemini-er", status="error", time_sec=None, reason=str(exc))

    # Fair timing: exclude API-key/model resolution overhead; include prompt
    # construction and the LLM call. Execution testing below is left out.
    t_ext = time.perf_counter()
    prompt = _generate_neq_prompt(schema_ddl, gold_sql, pred_sql)
    try:
        raw_text, _gen_elapsed = _call_gemini_generate(
            prompt=prompt,
            api_key=clean_key,
            model_id=model_id,
            thinking_level=thinking_lvl,
            timeout_s=timeout_s,
        )
        # Timed through counterexample -> SQL parsing (LASSO's timer also emits
        # INSERT statements); execution testing below remains untimed.
        if _parse_is_equivalent(raw_text):
            external_elapsed = time.perf_counter() - t_ext
            verdict, is_neq = ("EQ", False)
        else:
            dataset_sql = _parse_sql_inserts_from_llm(raw_text)
            external_elapsed = time.perf_counter() - t_ext
            if not dataset_sql.strip():
                verdict, is_neq = ("NO_DATASET", False)
            else:
                verdict, is_neq = _verify_dataset_neq(schema_ddl, dataset_sql, gold_sql, pred_sql)
        return _format_timing_result(
            "gemini-er",
            status="completed",
            time_sec=external_elapsed,
            verdict=verdict,
            is_neq=is_neq,
        )
    except TimeoutError as tex:
        return _format_timing_result(
            "gemini-er",
            status="timeout",
            time_sec=timeout_s,
            reason=str(tex),
        )
    except Exception as exc:
        return _format_timing_result(
            "gemini-er",
            status="error",
            time_sec=None,
            reason=str(exc)[:240],
        )


# ============================================================================
# Subprocess Execution Harness for Symbolic / Constraint Baseline Tools
# ============================================================================


def _run_subprocess_worker(
    tool_id: str,
    python_bin: str,
    payload: Dict[str, Any],
    timeout_s: float,
    extra_env: Optional[Dict[str, str]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    if cancel_event is not None and cancel_event.is_set():
        return _format_timing_result(tool_id, status="skipped", reason="Cancelled")

    env = os.environ.copy()
    z3_bin = _find_z3_binary()
    z3_dir = str(Path(z3_bin).parent) if "/" in z3_bin else ""
    py_dir = str(Path(python_bin).parent)
    extra_paths = [p for p in (py_dir, z3_dir, str(REPO_DIR / "venv" / "bin")) if p]
    env["PATH"] = ":".join(extra_paths + [env.get("PATH", "")])
    if extra_env:
        env.update(extra_env)

    cmd = [python_bin, str(Path(__file__).resolve()), "--worker", tool_id]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )

    def _kill_group() -> None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass

    # Multi-phase workers (e.g. XData) execute untimed SQLite execution_test
    # verification between 1-way and 2-way generation calls. Provide sufficient
    # untimed process-kill headroom while the worker strictly enforces `timeout_s`
    # on its timed generation budget.
    grace_s = 15.0 if tool_id == "xdata" else 4.0
    deadline = time.monotonic() + timeout_s + grace_s
    input_str = json.dumps(payload, ensure_ascii=False)
    done_evt = threading.Event()

    def _cancel_watcher() -> None:
        while not done_evt.wait(timeout=0.25):
            if cancel_event is not None and cancel_event.is_set():
                _kill_group()
                return

    if cancel_event is not None:
        threading.Thread(target=_cancel_watcher, daemon=True).start()

    stdout_chunks: List[str] = []
    stderr_chunks: List[str] = []
    marker_events: List[Tuple[str, float]] = []

    def _pump_stdout() -> None:
        try:
            for line in iter(proc.stdout.readline, ""):
                # Timestamp on the parent side as soon as the marker arrives.
                now = time.perf_counter()
                if line.startswith(WORKER_MARKER_PREFIX):
                    kind = line[len(WORKER_MARKER_PREFIX) :].strip()
                    if kind:
                        marker_events.append((kind, now))
                    continue
                stdout_chunks.append(line)
        except Exception:
            pass

    def _pump_stderr() -> None:
        try:
            for line in iter(proc.stderr.readline, ""):
                stderr_chunks.append(line)
        except Exception:
            pass

    t_start = time.perf_counter()
    try:
        try:
            if proc.stdin is not None:
                proc.stdin.write(input_str)
                proc.stdin.close()
        except Exception:
            pass

        t_out = threading.Thread(target=_pump_stdout, daemon=True)
        t_err = threading.Thread(target=_pump_stderr, daemon=True)
        t_out.start()
        t_err.start()

        t_out.join(timeout=max(0.0, deadline - time.monotonic()))
        timed_out = t_out.is_alive()
        if timed_out:
            _kill_group()
            t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        try:
            proc.wait(timeout=2.0)
        except Exception:
            _kill_group()
    except Exception as exc:
        _kill_group()
        return _format_timing_result(tool_id, status="error", reason=str(exc)[:240])
    finally:
        done_evt.set()

    if cancel_event is not None and cancel_event.is_set():
        return _format_timing_result(tool_id, status="skipped", reason="Cancelled")
    if timed_out:
        return _format_timing_result(
            tool_id,
            status="timeout",
            time_sec=timeout_s,
            reason=f"Timeout after {timeout_s:.0f}s",
        )

    stdout_data = "".join(stdout_chunks)
    stderr_data = "".join(stderr_chunks)
    external_sec = _elapsed_from_markers(t_start, marker_events)

    for line in reversed(stdout_data.splitlines()):
        if line.startswith(WORKER_JSON_PREFIX):
            try:
                data = json.loads(line[len(WORKER_JSON_PREFIX) :])
                status = str(data.get("status") or "error")
                # Externally measured wall time wins; the worker's own timer is
                # only a fallback for error paths that never reached a marker.
                reported_time = external_sec if external_sec is not None else data.get("time_sec")
                if status == "timeout":
                    reported_time = timeout_s
                elif status == "error":
                    reported_time = None
                return _format_timing_result(
                    tool_id,
                    status=status,
                    time_sec=reported_time,
                    verdict=data.get("verdict"),
                    is_neq=bool(data.get("is_neq")),
                    reason=data.get("reason"),
                )
            except Exception:
                break

    err_tail = (stderr_data.strip() or stdout_data.strip())[-240:]
    return _format_timing_result(
        tool_id,
        status="error",
        time_sec=None,
        reason=err_tail or f"{tool_id} exited with code {proc.returncode}",
    )


def _discover_xdata_pg_endpoint() -> Optional[Dict[str, str]]:
    """Find a reachable PostgreSQL server and ensure an isolated scratch DB exists."""
    candidates = [
        {
            "host": os.environ.get("EFFI_PG_HOST", "127.0.0.1"),
            "port": str(os.environ.get("EFFI_PG_PORT", "7001")),
            "user": os.environ.get("EFFI_PG_USER", "root"),
            "password": os.environ.get("EFFI_PG_PASSWORD", "123456"),
        },
        {
            "host": "127.0.0.1",
            "port": str(os.environ.get("POSTGRES_PORT", "54320")),
            "user": "postgres",
            "password": "postgres",
        },
        {
            "host": "127.0.0.1",
            "port": "5432",
            "user": "postgres",
            "password": "postgres",
        },
    ]

    try:
        psycopg2 = importlib.import_module("psycopg2")
    except Exception:
        return None

    for cfg in candidates:
        try:
            conn = psycopg2.connect(
                host=cfg["host"],
                port=int(cfg["port"]),
                user=cfg["user"],
                password=cfg["password"],
                dbname="postgres",
                connect_timeout=2,
            )
            conn.autocommit = True
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (XDATA_SCRATCH_DB,))
                    if not cur.fetchone():
                        cur.execute(f'CREATE DATABASE "{XDATA_SCRATCH_DB}"')
            finally:
                conn.close()

            # Ensure no stray permanent user tables/views remain in `public` so
            # XData's TableMap inspection starts from a clean catalog on every run.
            scratch_conn = psycopg2.connect(
                host=cfg["host"],
                port=int(cfg["port"]),
                user=cfg["user"],
                password=cfg["password"],
                dbname=XDATA_SCRATCH_DB,
                connect_timeout=2,
            )
            scratch_conn.autocommit = True
            try:
                with scratch_conn.cursor() as cur:
                    cur.execute(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                    )
                    for (tname,) in cur.fetchall():
                        safe_tname = str(tname).replace('"', '""')
                        cur.execute(f'DROP TABLE IF EXISTS "public"."{safe_tname}" CASCADE')
                    cur.execute(
                        "SELECT viewname FROM pg_views WHERE schemaname = 'public'"
                    )
                    for (vname,) in cur.fetchall():
                        safe_vname = str(vname).replace('"', '""')
                        cur.execute(f'DROP VIEW IF EXISTS "public"."{safe_vname}" CASCADE')
            finally:
                scratch_conn.close()
            return {**cfg, "dbname": XDATA_SCRATCH_DB}
        except Exception:
            continue
    return None


def run_single_baseline_tool(
    tool_id: str,
    schema_ddl: str,
    gold_sql: str,
    pred_sql: str,
    gemini_api_key: Optional[str] = None,
    sample_sql: str = "",
    timeout_s: float = DEFAULT_BASELINE_TIMEOUT_SEC,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Execute one baseline tool and return its timing result dictionary."""
    tid = (tool_id or "").strip().lower()
    if tid not in BASELINE_TOOL_BY_ID:
        return _format_timing_result(tid, status="error", reason=f"Unknown baseline tool: {tid}")

    if not _check_tool_available(tid):
        return _format_timing_result(tid, status="error", reason=f"{tid} is not installed in this environment")

    if tid == "gemini-er":
        return run_gemini_er_timing(
            schema_ddl=schema_ddl,
            gold_sql=gold_sql,
            pred_sql=pred_sql,
            api_key=gemini_api_key,
            timeout_s=timeout_s,
        )

    base_payload: Dict[str, Any] = {
        "schema_ddl": schema_ddl,
        "gold_sql": gold_sql,
        "pred_sql": pred_sql,
        "sample_sql": sample_sql,
        "timeout_s": timeout_s,
    }

    if tid == "xdata":
        with _XDATA_DB_LOCK:
            if cancel_event is not None and cancel_event.is_set():
                return _format_timing_result(tid, status="skipped", reason="Cancelled")
            pg_cfg = _discover_xdata_pg_endpoint()
            if not pg_cfg:
                return _format_timing_result(
                    tid,
                    status="error",
                    reason="PostgreSQL scratch service unavailable for XData",
                )
            base_payload["pg_cfg"] = pg_cfg
            base_payload["z3_bin"] = _find_z3_binary()
            return _run_subprocess_worker(
                tool_id=tid,
                python_bin=_find_venv_python(".xdata_venv"),
                payload=base_payload,
                timeout_s=timeout_s,
                cancel_event=cancel_event,
            )

    venv_map = {
        "sqlwitness": ".sqlwitness_venv",
        "parseval": ".parseval_venv",
        "polygon": ".polygon_venv",
        "spotit": ".spotit_venv",
    }
    return _run_subprocess_worker(
        tool_id=tid,
        python_bin=_find_venv_python(venv_map[tid]),
        payload=base_payload,
        timeout_s=timeout_s,
        cancel_event=cancel_event,
    )


def run_all_baselines(
    schema_ddl: str,
    gold_sql: str,
    pred_sql: str,
    gemini_api_key: Optional[str] = None,
    sample_sql: str = "",
    requested_tools: Optional[List[str]] = None,
    timeout_s: float = DEFAULT_BASELINE_TIMEOUT_SEC,
    on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Execute all (or selected) Equivalence Refutation baseline tools sequentially,
    one tool at a time (no parallelism). Optionally emits live progress callbacks
    (`baseline_start`, `baseline_result`, `baselines_complete`).
    """
    if requested_tools:
        tool_ids = [t.strip().lower() for t in requested_tools if t.strip().lower() in BASELINE_TOOL_BY_ID]
    else:
        tool_ids = [spec["id"] for spec in BASELINE_TOOL_SPECS]

    results_by_id: Dict[str, Dict[str, Any]] = {}
    has_key = bool((gemini_api_key or "").strip())

    for tid in tool_ids:
        if cancel_event is not None and cancel_event.is_set():
            res = _format_timing_result(tid, status="skipped", reason="Cancelled")
        elif tid == "gemini-er" and not has_key:
            res = _format_timing_result(
                "gemini-er",
                status="skipped",
                time_sec=None,
                reason="Skipped (no Gemini API key provided)",
            )
        else:
            if on_event:
                spec = BASELINE_TOOL_BY_ID[tid]
                on_event(
                    "baseline_start",
                    {
                        "tool": tid,
                        "label": spec["label"],
                        "color": spec["color"],
                        "status": "running",
                    },
                )
            try:
                res = run_single_baseline_tool(
                    tid,
                    schema_ddl,
                    gold_sql,
                    pred_sql,
                    gemini_api_key,
                    sample_sql,
                    timeout_s,
                    cancel_event,
                )
            except Exception as exc:
                res = _format_timing_result(tid, status="error", reason=str(exc)[:240])

        results_by_id[tid] = res
        if on_event:
            on_event("baseline_result", res)

    ordered_results = [results_by_id[tid] for tid in tool_ids if tid in results_by_id]
    summary = {"tools": ordered_results}
    if on_event:
        on_event("baselines_complete", summary)
    return summary


# ============================================================================
# Isolated Subprocess Worker Implementations (Invoked via `--worker <tool_id>`)
# ============================================================================


def _polygon_dict_to_inserts(cex_dict: Dict[str, Any], schema_out: List[Dict[str, Any]]) -> str:
    statements: List[str] = []
    for table_info in schema_out:
        table_name = table_info["TableName"]
        rows = cex_dict.get(table_name.lower(), cex_dict.get(table_name, []))
        if not rows or len(rows) < 2:
            continue
        col_names = rows[0]
        table_data = rows[1:]
        cols_str = ", ".join(f'"{c}"' for c in col_names)
        for row in table_data:
            vals: List[str] = []
            for val in row:
                if val is None:
                    vals.append("NULL")
                elif isinstance(val, str):
                    escaped = val.replace("'", "''")
                    vals.append(f"'{escaped}'")
                elif isinstance(val, bool):
                    vals.append("1" if val else "0")
                else:
                    vals.append(str(val))
            statements.append(f'INSERT INTO "{table_name}" ({cols_str}) VALUES ({", ".join(vals)});')
    return "\n".join(statements)


def _spotit_dict_to_inserts(cex_dict: Dict[str, Any], spotit_schema: Dict[str, Any]) -> str:
    statements: List[str] = []
    for table_name in spotit_schema:
        rows = cex_dict.get(table_name.lower(), cex_dict.get(table_name, []))
        if not rows or len(rows) < 2:
            continue
        col_names = rows[0]
        table_data = rows[1:]
        cols_str = ", ".join(f'"{c}"' for c in col_names)
        for row in table_data:
            vals: List[str] = []
            for val in row:
                if val is None:
                    vals.append("NULL")
                elif isinstance(val, str):
                    escaped = val.replace("'", "''")
                    vals.append(f"'{escaped}'")
                elif isinstance(val, bool):
                    vals.append("1" if val else "0")
                else:
                    vals.append(str(val))
            statements.append(f'INSERT INTO "{table_name}" ({cols_str}) VALUES ({", ".join(vals)});')
    return "\n".join(statements)


def _worker_sqlwitness(payload: Dict[str, Any]) -> Dict[str, Any]:
    sqlwitness_dir = EXPERIMENTS_DIR / "originals" / "SQLWitness"
    if not sqlwitness_dir.is_dir():
        sqlwitness_dir = EXPERIMENTS_DIR / "SQLWitness"
    for p in (str(sqlwitness_dir), str(EXPERIMENTS_DIR), str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    logging.getLogger("logger").setLevel(logging.CRITICAL)
    build_bm = importlib.import_module("build_benchmarks")
    sw_mod = importlib.import_module("sqlwitness")
    sh_mod = importlib.import_module("sqlwitness.online.schema_handler")
    runner_mod = importlib.import_module("sqlwitness.online.runner")
    sqlglot = importlib.import_module("sqlglot")

    schema_ddl = payload["schema_ddl"]
    gold_sql = payload["gold_sql"]
    pred_sql = payload["pred_sql"]
    timeout_s = float(payload.get("timeout_s", 30.0))

    # Fair timing: exclude interpreter startup, module imports and harness temp-dir
    # setup; include the tool's own schema parsing / setup and solver search.
    # Execution-testing validation below is deliberately left outside this timer.
    with tempfile.TemporaryDirectory(prefix="lasso_sw_") as tmpdir:
        prev_cwd = os.getcwd()
        os.chdir(tmpdir)
        try:
            t0 = time.perf_counter()
            _emit_worker_marker("tool_start")
            poly_data = build_bm.sanitize_polygon_schema(
                build_bm.parse_ddl_to_polygon(schema_ddl, "demo")
            )
            tables_list = poly_data.get("Tables", [])
            constraints = build_bm.parse_polygon_constraints(schema_ddl, "demo")
            if tables_list:
                schema_handler = sh_mod.SchemaHandler.from_schema(tables_list)
            else:
                asts = [
                    a
                    for a in sqlglot.parse(schema_ddl, read="sqlite")
                    if isinstance(a, sqlglot.exp.Create) and a.kind == "TABLE"
                ]
                schema_handler = sh_mod.SchemaHandler.from_ast(asts)

            with (
                open(os.devnull, "w") as devnull,
                contextlib.redirect_stdout(devnull),
                contextlib.redirect_stderr(devnull),
            ):
                refuted, cex_data, elapsed, _iters = sw_mod.counterexample(
                    schema=schema_handler.schema,
                    constraints=constraints,
                    groundtruth_query=gold_sql,
                    candidate_query=pred_sql,
                    dialect="sqlite",
                    timeout=timeout_s,
                    iteration=100,
                    use_multiprocessing=False,
                )
            wall = time.perf_counter() - t0
            # Timeout is decided by the tool's own search clock; the reported time
            # is the external wall clock including schema parsing/setup and the
            # counterexample -> SQL conversion (LASSO also emits INSERTs in its timer).
            tool_elapsed = float(elapsed) if (elapsed is not None and float(elapsed) >= 0.0) else wall
            if tool_elapsed >= timeout_s:
                return {"status": "timeout", "time_sec": timeout_s, "verdict": "TIMEOUT", "is_neq": False, "reason": f"Timeout after {timeout_s:.0f}s"}

            # Timed: convert SQLWitness counterexample data to SQL INSERT statements.
            inserts_sql = ""
            if refuted and isinstance(cex_data, dict):
                try:
                    db_runner = runner_mod.DatabaseRunner(
                        schema_handler=schema_handler,
                        table_data=cex_data,
                        dialect_name="sqlite",
                        constraints=constraints or [],
                    )
                    all_inserts = db_runner._generate_all_inserts()
                    stmts = [
                        (s.strip() if s.strip().endswith(";") else f"{s.strip()};")
                        for sublist in all_inserts
                        for s in sublist
                        if s and s.strip()
                    ]
                    inserts_sql = "\n".join(stmts)
                except Exception:
                    inserts_sql = ""

            _emit_worker_marker("tool_end")
            final_t = time.perf_counter() - t0

            # Untimed: Validate SQLWitness counterexample via execution_test
            if refuted and isinstance(cex_data, dict):
                verdict, is_neq = _verify_dataset_neq(schema_ddl, inserts_sql, gold_sql, pred_sql)
            elif refuted:
                verdict, is_neq = ("NO_CEX", False)
            else:
                verdict, is_neq = ("EQ", False)

            return {"status": "completed", "time_sec": final_t, "verdict": verdict, "is_neq": is_neq}
        finally:
            os.chdir(prev_cwd)


def _worker_parseval(payload: Dict[str, Any]) -> Dict[str, Any]:
    parseval_src = EXPERIMENTS_DIR / "originals" / "ParSEval" / "src"
    if not parseval_src.is_dir():
        parseval_src = EXPERIMENTS_DIR / "ParSEval" / "src"
    for p in (str(parseval_src), str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    disprover_mod = importlib.import_module("parseval.disprover")
    states_mod = importlib.import_module("parseval.states")

    schema_ddl = payload["schema_ddl"]
    gold_sql = payload["gold_sql"]
    pred_sql = payload["pred_sql"]

    with tempfile.TemporaryDirectory(prefix="lasso_pe_") as tmpdir:
        db_path = os.path.join(tmpdir, "parseval.db")
        conn_str = f"sqlite:///{db_path}"
        # Fair timing: exclude interpreter startup, imports and temp-dir setup;
        # include ParSEval's Disprover construction and symbolic generation.
        _emit_worker_marker("tool_start")
        with (
            open(os.devnull, "w") as devnull,
            contextlib.redirect_stdout(devnull),
            contextlib.redirect_stderr(devnull),
        ):
            disprover = disprover_mod.Disprover(
                sql1=gold_sql,
                sql2=pred_sql,
                schema=schema_ddl,
                dialect="sqlite",
                connection_string=conn_str,
                semantics="bag",
            )
            res = disprover.disprove()

        _emit_worker_marker("tool_end")
        verdict_enum = getattr(res, "verdict", None)
        err_msg = str(getattr(res, "error_msg", "") or "")
        dg_time = float(
            getattr(
                res,
                "data_gen_time",
                getattr(getattr(res, "generation", None), "elapsed_time", 0.0),
            )
            or 0.0
        )

        if verdict_enum == states_mod.Verdict.NEQ:
            cex_sql = str(getattr(res, "dataset_sql", "") or "")
            if cex_sql.strip():
                verdict, is_neq = _verify_dataset_neq(schema_ddl, cex_sql, gold_sql, pred_sql)
            else:
                verdict, is_neq = ("NO_CEX", False)
            return {"status": "completed", "time_sec": dg_time, "verdict": verdict, "is_neq": is_neq}

        if verdict_enum == states_mod.Verdict.EQ or "Both queries returned empty results" in err_msg:
            verdict_str = "EQ_EXEC" if "Both queries returned empty results" in err_msg else "EQ"
            return {"status": "completed", "time_sec": dg_time, "verdict": verdict_str, "is_neq": False}

        return {
            "status": "error",
            "time_sec": None,
            "verdict": "TOOL_ERROR",
            "is_neq": False,
            "reason": (err_msg or f"ParSEval returned {verdict_enum}")[:200],
        }


def _worker_polygon(payload: Dict[str, Any]) -> Dict[str, Any]:
    poly_root = REPO_DIR / "polygon"
    if not poly_root.is_dir():
        poly_root = EXPERIMENTS_DIR / "originals" / "polygon-artifact-evaluation-extracted"
    for p in (str(poly_root), str(EXPERIMENTS_DIR), str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    logging.getLogger("logger").setLevel(logging.CRITICAL)
    build_bm = importlib.import_module("build_benchmarks")
    poly_env_mod = importlib.import_module("polygon.environment")
    sqlglot = importlib.import_module("sqlglot")

    schema_ddl = payload["schema_ddl"]
    gold_sql = payload["gold_sql"]
    pred_sql = payload["pred_sql"]
    timeout_s = int(max(5, round(float(payload.get("timeout_s", 30.0)))))

    # Fair timing: exclude interpreter startup and module imports; include the
    # tool's own schema/constraint extraction, SQL transpilation, environment
    # construction and solver check. Execution testing below is left out.
    t0 = time.perf_counter()
    _emit_worker_marker("tool_start")

    poly_data = build_bm.sanitize_polygon_schema(
        build_bm.parse_ddl_to_polygon(schema_ddl, "demo")
    )
    schema_out = poly_data.get("Tables", [])
    constraints_out = build_bm.parse_polygon_constraints(schema_ddl, "demo")
    if not schema_out:
        return {"status": "error", "time_sec": None, "verdict": "TOOL_ERROR", "is_neq": False, "reason": "Failed to extract Polygon schema"}

    try:
        gold_mysql = sqlglot.transpile(gold_sql, read="sqlite", write="mysql")[0]
    except Exception:
        gold_mysql = gold_sql
    try:
        pred_mysql = sqlglot.transpile(pred_sql, read="sqlite", write="mysql")[0]
    except Exception:
        pred_mysql = pred_sql

    default_k = {
        k: 4
        for k in (
            "filter",
            "project",
            "union",
            "inner join",
            "left join",
            "right join",
            "full join",
            "product",
            "order by",
        )
    }
    with (
        open(os.devnull, "w") as devnull,
        contextlib.redirect_stdout(devnull),
        contextlib.redirect_stderr(devnull),
    ):
        env = poly_env_mod.Environment(
            schema_out,
            constraints_out,
            bound=2,
            default_k=default_k,
            time_budget=timeout_s,
        )
        _eq, cex, _chk_time, _total_time, ret = env.check(
            gold_mysql,
            pred_mysql,
            use_precise_encoding=False,
        )

    ret_status = (ret or {}).get("status", "ERR")
    if ret_status == "TIMEOUT":
        return {"status": "timeout", "time_sec": float(timeout_s), "verdict": "TIMEOUT", "is_neq": False, "reason": f"Timeout after {timeout_s}s"}
    if ret_status == "ERR":
        return {"status": "error", "time_sec": None, "verdict": "TOOL_ERROR", "is_neq": False, "reason": str((ret or {}).get("error") or "Polygon unsupported SQL")}

    # Timed: convert Polygon counterexample to SQL INSERT statements (LASSO
    # likewise emits INSERTs inside its timed generation call).
    inserts_sql = ""
    if ret_status == "NEQ" and isinstance(cex, dict):
        inserts_sql = _polygon_dict_to_inserts(cex, schema_out)

    _emit_worker_marker("tool_end")
    final_t = time.perf_counter() - t0

    # Untimed: Validate Polygon counterexample via execution_test
    if ret_status == "NEQ" and isinstance(cex, dict):
        verdict, is_neq = _verify_dataset_neq(schema_ddl, inserts_sql, gold_sql, pred_sql)
    elif ret_status == "NEQ":
        verdict, is_neq = ("NO_CEX", False)
    else:
        verdict, is_neq = ("EQ", False)

    return {"status": "completed", "time_sec": final_t, "verdict": verdict, "is_neq": is_neq}


def _worker_spotit(payload: Dict[str, Any]) -> Dict[str, Any]:
    spotit_root = EXPERIMENTS_DIR / "originals" / "SpotIt-plus"
    if not spotit_root.is_dir():
        spotit_root = EXPERIMENTS_DIR / "SpotIt-plus"
    verieql_dir = spotit_root / "verieql"
    for p in (str(verieql_dir), str(EXPERIMENTS_DIR), str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    logging.getLogger("logger").setLevel(logging.CRITICAL)
    schema_translator = importlib.import_module("schema_translator")
    build_bm = importlib.import_module("build_benchmarks")
    verieql_mod = importlib.import_module("verieql")
    constants_mod = importlib.import_module("constants")

    schema_ddl = payload["schema_ddl"]
    gold_sql = payload["gold_sql"]
    pred_sql = payload["pred_sql"]

    # Fair timing: exclude interpreter startup and module imports; include the
    # tool's own schema translation, SQL rewriting/encoding analysis and the
    # verification invocation (including any retry). Execution testing is left out.
    t0 = time.perf_counter()
    _emit_worker_marker("tool_start")

    kw_table_re = re.compile(
        r"\b(FROM|JOIN|INTO)\s+(ORDER|GROUP|USER|TRANSACTION|KEY|PLAN|CHECK)\b(?!\s+BY\b)",
        re.IGNORECASE,
    )
    kw_dot_re = re.compile(
        r"\b(ORDER|GROUP|USER|TRANSACTION|KEY|PLAN|CHECK)\.",
        re.IGNORECASE,
    )

    def _quote_spotit_sql(sql_text: str) -> str:
        s = kw_table_re.sub(lambda m: f'{m.group(1)} "{m.group(2).upper()}"', sql_text)
        return kw_dot_re.sub(lambda m: f'"{m.group(1).upper()}".', s)

    uir = schema_translator.parse_ddl_to_uir(schema_ddl)
    spotit_schema, constraints_to_use = schema_translator.uir_to_spotit_format(uir)
    if not spotit_schema:
        return {"status": "error", "time_sec": None, "verdict": "TOOL_ERROR", "is_neq": False, "reason": "Failed to parse schema for SpotIT"}

    safe_gold = _quote_spotit_sql(gold_sql)
    safe_pred = _quote_spotit_sql(pred_sql)

    date_keys = (
        "STRFTIME",
        "JULIANDAY",
        "DATE_FORMAT",
        "DATEDIFF",
        "DATE_ADD",
        "DATE_SUB",
        "CURDATE",
        "CURRENT_DATE",
        "CURRENT_TIMESTAMP",
        "NOW",
    )
    upper_pair = (safe_pred.upper(), safe_gold.upper())
    encode_date = any(k in q for k in date_keys for q in upper_pair) or any(
        re.search(constants_mod.DATE_SHIFT_PATTERN, q) is not None for q in upper_pair
    )
    encode_string = encode_date or any(
        k in q for k in (" LIKE ", "SUBSTR", "||") for q in upper_pair
    )

    config: Dict[str, Any] = {
        "generate_code": True,
        "timer": True,
        "show_counterexample": True,
        "dialect": constants_mod.DIALECT.MYSQL,
        "all_null_is_deleted": True,
        "encode_date": encode_date,
        "encode_string": encode_string,
    }

    def _invoke(cfg: Dict[str, Any]) -> Dict[str, Any]:
        with (
            open(os.devnull, "w") as devnull,
            contextlib.redirect_stdout(devnull),
            contextlib.redirect_stderr(devnull),
        ):
            return verieql_mod.verify_sql_equivalence(
                safe_pred,
                safe_gold,
                spotit_schema,
                bound_size=2,
                constraints=constraints_to_use,
                **cfg,
            )

    try:
        vr = _invoke(config)
    except Exception as first_exc:
        if "encode_date = True" in str(first_exc) and not config.get("encode_date"):
            retry_cfg = {**config, "encode_date": True, "encode_string": True}
            vr = _invoke(retry_cfg)
        else:
            return {"status": "error", "time_sec": None, "verdict": "TOOL_ERROR", "is_neq": False, "reason": str(first_exc)[:200]}
    equivalent = isinstance(vr, dict) and bool(vr.get("equivalent"))
    cex = vr.get("counterexample") if isinstance(vr, dict) else None

    # Timed: convert SpotIT counterexample to SQL INSERT statements (LASSO
    # likewise emits INSERTs inside its timed generation call).
    inserts_sql = ""
    if not equivalent and cex is not None:
        if isinstance(cex, str):
            inserts_sql = "\n".join(
                f"{stmt.strip()};"
                for stmt in cex.split(";")
                if stmt.strip().upper().startswith("INSERT")
            )
        elif isinstance(cex, dict):
            inserts_sql = _spotit_dict_to_inserts(cex, spotit_schema)

    _emit_worker_marker("tool_end")
    final_t = time.perf_counter() - t0

    # Untimed: Validate SpotIT counterexample via execution_test
    if equivalent:
        verdict, is_neq = ("EQ", False)
    elif cex is None:
        verdict, is_neq = ("NO_CEX", False)
    else:
        verdict, is_neq = _verify_dataset_neq(schema_ddl, inserts_sql, gold_sql, pred_sql)
        if verdict.startswith("ERROR") and inserts_sql:
            spotit_ddl = schema_translator.transform_ddl_for_spotit(uir)
            clean_gold = build_bm.clean_up_spotit_sql(gold_sql)
            clean_pred = build_bm.clean_up_spotit_sql(pred_sql)
            verdict, is_neq = _verify_dataset_neq(spotit_ddl, inserts_sql, clean_gold, clean_pred)

    return {"status": "completed", "time_sec": final_t, "verdict": verdict, "is_neq": is_neq}


def _strip_sql_comments(sql_text: str) -> str:
    """
    Strip `-- ...` line comments and `/* ... */` block comments outside single-
    and double-quoted literals.

    XData's `Utilities.createQueries` crashes with `StringIndexOutOfBoundsException`
    whenever a `/* ... */` comment begins at column 0 (which `sqlglot` emits when
    transpiling `--` comments) and silently swallows the exception, loading zero
    tables into PostgreSQL.
    """
    if not sql_text:
        return ""

    out: List[str] = []
    n = len(sql_text)
    i = 0
    while i < n:
        ch = sql_text[i]
        if ch == "'":
            out.append(ch)
            i += 1
            while i < n:
                c2 = sql_text[i]
                out.append(c2)
                i += 1
                if c2 == "'":
                    if i < n and sql_text[i] == "'":
                        out.append("'")
                        i += 1
                    else:
                        break
        elif ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                c2 = sql_text[i]
                out.append(c2)
                i += 1
                if c2 == '"':
                    if i < n and sql_text[i] == '"':
                        out.append('"')
                        i += 1
                    else:
                        break
        elif ch == "-" and i + 1 < n and sql_text[i + 1] == "-":
            i += 2
            while i < n and sql_text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and sql_text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql_text[i] == "*" and sql_text[i + 1] == "/"):
                i += 1
            i = i + 2 if i + 1 < n else n
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _resolve_xdata_runtime_paths() -> Tuple[Path, str, str]:
    """
    Resolve `(xdata_root, z3_lib_dir, java_classpath)` without importing
    `evaluate_xdata` (which eagerly loads the 3.4 MB `schemas.json` on import).
    """
    env_root = os.environ.get("XDATA_ROOT")
    if env_root:
        xdata_root = Path(env_root)
    elif (EXPERIMENTS_DIR / "originals" / "XData-DataGen").is_dir():
        xdata_root = EXPERIMENTS_DIR / "originals" / "XData-DataGen"
    elif (EXPERIMENTS_DIR / "originals" / "xdatapublic").is_dir():
        xdata_root = EXPERIMENTS_DIR / "originals" / "xdatapublic"
    else:
        xdata_root = EXPERIMENTS_DIR / "XData-DataGen"

    default_z3 = (
        xdata_root / "xdata" / "z3"
        if (xdata_root / "xdata" / "z3").is_dir()
        else xdata_root / "Z3files"
    )
    z3_lib_dir = os.environ.get("XDATA_Z3_LIB_DIR", str(default_z3))
    bin_dir = os.environ.get("XDATA_BIN_DIR", str(xdata_root / "bin"))
    default_jars = (
        xdata_root / "xdata" / "jars"
        if (xdata_root / "xdata" / "jars").is_dir()
        else xdata_root / "XData" / "jars"
    )
    jars_dir = Path(os.environ.get("XDATA_JARS_DIR", str(default_jars)))

    env_cp = os.environ.get("JAVA_CLASSPATH")
    if env_cp:
        java_cp = env_cp
    else:
        jar_names = [
            "postgresql-42.7.4.jar",
            "jsqlparser-5.0.jar",
            "sqlbuilder-3.0.2.jar",
            "com.microsoft.z3.jar",
            "sqlite-jdbc-3.45.2.0.jar",
            "tomcat-jdbc-7.0.54.jar",
            "tomcat-juli-7.0.54.jar",
            "automaton.jar",
            "derby-10.8.jar",
            "google-collect-1.0-rc2.jar",
            "gson-2.2.4.jar",
            "ojdbc6-11.2.0.2.0.jar",
            "uncommons-maths-1.2.jar",
            "mysql-connector-java-8.0.16.jar",
            "slf4j-api-2.0.9.jar",
        ]
        java_cp = ":".join([bin_dir] + [str(jars_dir / j) for j in jar_names])

    return xdata_root, z3_lib_dir, java_cp


def _prepare_xdata_postgres_ddl(sqlite_ddl: str, sqlglot_mod: Any) -> str:
    """
    Convert SQLite DDL into comment-free PostgreSQL `CREATE TABLE` DDL compatible
    with XData's `GenerateDataSet.loadSchema` and `TableMap` domain check extractor.
    """
    cleaned_ddl = _strip_sql_comments(sqlite_ddl)
    if not cleaned_ddl.strip():
        return ""

    exp = sqlglot_mod.exp
    stmts = [stmt.strip() for stmt in cleaned_ddl.split(";") if stmt.strip()]
    table_stmts: Dict[str, str] = {}
    deps: Dict[str, set] = {}

    for stmt in stmts:
        m = re.search(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\"`\w]+)", stmt, re.I)
        if m:
            tname = m.group(1).replace('"', "").replace("`", "").lower()
            table_stmts[tname] = stmt
            ref_matches = re.findall(r"REFERENCES\s+([\"`\w]+)", stmt, re.I)
            deps[tname] = {
                r.replace('"', "").replace("`", "").lower()
                for r in ref_matches
                if r.replace('"', "").replace("`", "").lower() != tname
            }

    if not table_stmts:
        return ""

    ordered: List[str] = []
    visited: set = set()
    visiting: set = set()

    def _visit(t: str) -> None:
        if t in visiting:
            return
        if t not in visited:
            visiting.add(t)
            for parent in sorted(deps.get(t, ())):
                if parent in table_stmts:
                    _visit(parent)
            visiting.remove(t)
            visited.add(t)
            ordered.append(t)

    for t in table_stmts:
        _visit(t)

    ordered_ddl = ";\n".join(table_stmts[t] for t in ordered if t in table_stmts) + ";"
    ordered_ddl = re.sub(r"\bTEXT\s*\(\s*(\d+)\s*\)", r"VARCHAR(\1)", ordered_ddl, flags=re.I)
    ordered_ddl = re.sub(
        r"\b(?:FLOAT|REAL)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)",
        r"NUMERIC(\1, \2)",
        ordered_ddl,
        flags=re.I,
    )
    ordered_ddl = re.sub(
        r"\b(?:FLOAT|REAL)\s*\(\s*(\d+)\s*\)",
        r"NUMERIC(\1)",
        ordered_ddl,
        flags=re.I,
    )

    try:
        try:
            parsed = sqlglot_mod.parse(ordered_ddl, read="postgres")
        except Exception:
            parsed = sqlglot_mod.parse(ordered_ddl, read="sqlite")

        for stmt in parsed:
            if stmt is None:
                continue
            stmt.comments = None
            for node in stmt.walk():
                node.comments = None
                if isinstance(node, exp.Identifier):
                    node.set("this", node.this.lower())

        col_checks: Dict[Tuple[str, str], str] = {}
        fk_relations: List[Tuple[str, List[str], str, List[str]]] = []
        create_tables = [
            stmt
            for stmt in parsed
            if isinstance(stmt, exp.Create) and isinstance(stmt.this, exp.Schema)
        ]

        for create in create_tables:
            # Strip IF NOT EXISTS so GenerateDataSet.loadSchema reliably rewrites
            # `CREATE TABLE <t>` -> `create temporary table <t>`.
            create.set("exists", False)
            schema = create.this
            tname = (schema.this.name if hasattr(schema.this, "name") else str(schema.this)).lower()
            for expr in schema.expressions:
                if isinstance(expr, exp.ColumnDef):
                    col_name = (expr.this.name if hasattr(expr.this, "name") else str(expr.this)).lower()
                    for constraint in expr.find_all(exp.ColumnConstraint):
                        if isinstance(constraint.kind, (exp.CheckColumnConstraint, exp.Check)):
                            col_checks[(tname, col_name)] = constraint.kind.this.sql(dialect="postgres")
                elif isinstance(expr, exp.ForeignKey):
                    child_cols = [
                        (c.name if hasattr(c, "name") else str(c)).lower()
                        for c in expr.expressions
                        if isinstance(c, (exp.Column, exp.Identifier))
                    ]
                    ref = expr.args.get("reference") or expr.find(exp.Reference)
                    if ref:
                        schema_node = ref.this if isinstance(ref.this, exp.Schema) else ref
                        table_node = (
                            schema_node.this
                            if isinstance(schema_node.this, exp.Table)
                            else (schema_node.find(exp.Table) or schema_node)
                        )
                        parent_table = (
                            table_node.name if hasattr(table_node, "name") else str(table_node)
                        ).lower()
                        parent_cols = [
                            (c.name if hasattr(c, "name") else str(c)).lower()
                            for c in schema_node.expressions
                            if isinstance(c, (exp.Column, exp.Identifier))
                        ]
                        if len(child_cols) == len(parent_cols):
                            fk_relations.append((tname, child_cols, parent_table, parent_cols))

        changed = True
        while changed:
            changed = False
            for child_t, child_cols, parent_t, parent_cols in fk_relations:
                for c_col, p_col in zip(child_cols, parent_cols):
                    if (parent_t, p_col) in col_checks and (child_t, c_col) not in col_checks:
                        try:
                            p_expr = sqlglot_mod.parse_one(col_checks[(parent_t, p_col)], read="postgres")
                            for node in p_expr.walk():
                                node_name = (
                                    node.name
                                    if hasattr(node, "name")
                                    else str(node.this if hasattr(node, "this") else node)
                                ).lower()
                                if isinstance(node, exp.Column) and node_name == p_col:
                                    node.set("this", exp.to_identifier(c_col))
                                elif isinstance(node, exp.Identifier) and node_name == p_col:
                                    node.set("this", c_col)
                            col_checks[(child_t, c_col)] = p_expr.sql(dialect="postgres")
                            changed = True
                        except Exception:
                            pass

        for create in create_tables:
            schema = create.this
            tname = (schema.this.name if hasattr(schema.this, "name") else str(schema.this)).lower()
            for expr in list(schema.expressions):
                if isinstance(expr, exp.ColumnDef) and "constraints" in expr.args:
                    expr.args["constraints"] = [
                        c
                        for c in expr.args["constraints"]
                        if not isinstance(c.kind, (exp.CheckColumnConstraint, exp.Check))
                    ]
                elif isinstance(expr, exp.Check):
                    schema.expressions.remove(expr)
                elif isinstance(expr, exp.Constraint) and expr.find(exp.CheckColumnConstraint):
                    schema.expressions.remove(expr)

            existing_named_checks = {
                str(expr.this).lower()
                for expr in schema.expressions
                if isinstance(expr, exp.Constraint)
            }
            for (t, c), chk_sql in sorted(col_checks.items()):
                if t == tname:
                    expected_cname = f"{t}_{c}_check".lower()
                    if expected_cname not in existing_named_checks:
                        try:
                            chk_expr = sqlglot_mod.parse_one(chk_sql, read="postgres")
                            table_constraint = exp.Constraint(
                                this=exp.to_identifier(expected_cname),
                                expressions=[exp.CheckColumnConstraint(this=chk_expr)],
                            )
                            schema.expressions.append(table_constraint)
                            existing_named_checks.add(expected_cname)
                        except Exception:
                            pass

        res_ddl = ";\n".join(
            stmt.sql(dialect="postgres") for stmt in parsed if stmt is not None
        ) + ";"
    except Exception:
        res_ddl = ordered_ddl

    return _strip_sql_comments(res_ddl)


_EPSILON_GC_SUPPORTED: Optional[bool] = None


def _java_supports_epsilon_gc() -> bool:
    """Return True if the installed Java runtime supports `-XX:+UseEpsilonGC`."""
    global _EPSILON_GC_SUPPORTED
    if _EPSILON_GC_SUPPORTED is not None:
        return _EPSILON_GC_SUPPORTED
    java_bin = shutil.which("java")
    if not java_bin:
        _EPSILON_GC_SUPPORTED = False
        return False
    try:
        res = subprocess.run(
            [
                java_bin,
                "-XX:+UnlockExperimentalVMOptions",
                "-XX:+UseEpsilonGC",
                "-Xmx128m",
                "-version",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
        )
        _EPSILON_GC_SUPPORTED = res.returncode == 0
    except Exception:
        _EPSILON_GC_SUPPORTED = False
    return _EPSILON_GC_SUPPORTED


def _ensure_xdata_web_override_classes(xdata_root: Path, java_cp: str) -> Optional[str]:
    """
    Compile and cache deterministic/isolated Java overrides for XData in the web demo
    without modifying `experiments/originals/XData-DataGen`:

    1. `PopulateTestData`: sorts `m.getFuncDecls()` alphabetically while keeping XData's
       authentic `ConstraintGenerator.ctx` intact (paired with `-XX:+UseEpsilonGC` on the
       short-lived `XDataBridge` JVM so asynchronous GC finalizers never mutate Z3's
       internal AST-ID free-list mid-run).
    2. `GenerateDataSet`: writes temporary schema/sample SQL into the per-run isolated
       `Configuration.homeDir` instead of the shared hardcoded `/tmp/dummy` path.
    3. `QueryStructureForDataGen`: replaces unseeded `new Random()` fallback string domain
       padding with a deterministic seeded generator.
    """
    javac_bin = shutil.which("javac")
    src_root = xdata_root / "XData"
    ptd_src = src_root / "testDataGen" / "PopulateTestData.java"
    gds_src = src_root / "testDataGen" / "GenerateDataSet.java"
    qsd_src = src_root / "parsing" / "QueryStructureForDataGen.java"
    if not javac_bin or not (ptd_src.is_file() and gds_src.is_file() and qsd_src.is_file()):
        return None

    try:
        ptd_raw = ptd_src.read_text(encoding="utf-8", errors="replace")
        gds_raw = gds_src.read_text(encoding="utf-8", errors="replace")
        qsd_raw = qsd_src.read_text(encoding="utf-8", errors="replace")

        digest = hashlib.sha256(
            (ptd_raw + "\0" + gds_raw + "\0" + qsd_raw + "\0v2").encode("utf-8")
        ).hexdigest()[:12]
        cache_dir = Path(tempfile.gettempdir()) / f"lasso_xdata_web_override_{digest}"
        marker_file = cache_dir / ".ready"
        if marker_file.is_file():
            return str(cache_dir)

        ptd_patched = ptd_raw.replace(
            "\t\tfor (FuncDecl decl : m.getFuncDecls()) {",
            (
                "\t\tFuncDecl[] sortedDecls = m.getFuncDecls();\n"
                "\t\tjava.util.Arrays.sort(sortedDecls, (a, b) -> a.getName().toString().compareTo(b.getName().toString()));\n"
                "\t\tfor (FuncDecl decl : sortedDecls) {"
            ),
            1,
        )

        gds_patched = gds_raw.replace(
            '"/tmp/dummy"',
            'new File(Configuration.homeDir, "dummy_sql.tmp").getAbsolutePath()',
        )

        qsd_patched = qsd_raw.replace(
            "\tpublic static String getRandomString() {",
            "\tprivate static final Random DETERMINISTIC_RNG = new Random(12345L);\n\tpublic static String getRandomString() {",
            1,
        ).replace(
            "Random random = new Random();",
            "Random random = DETERMINISTIC_RNG;",
            1,
        )

        if "sortedDecls" not in ptd_patched:
            return None

        build_dir = Path(
            tempfile.mkdtemp(prefix=f"lasso_xdata_build_{digest}_")
        )
        try:
            (build_dir / "src" / "testDataGen").mkdir(parents=True, exist_ok=True)
            (build_dir / "src" / "parsing").mkdir(parents=True, exist_ok=True)
            out_classes = build_dir / "classes"
            out_classes.mkdir(parents=True, exist_ok=True)

            f1 = build_dir / "src" / "testDataGen" / "PopulateTestData.java"
            f2 = build_dir / "src" / "testDataGen" / "GenerateDataSet.java"
            f3 = build_dir / "src" / "parsing" / "QueryStructureForDataGen.java"
            f1.write_text(ptd_patched, encoding="utf-8")
            f2.write_text(gds_patched, encoding="utf-8")
            f3.write_text(qsd_patched, encoding="utf-8")

            subprocess.run(
                [
                    javac_bin,
                    "-cp",
                    java_cp,
                    "-d",
                    str(out_classes),
                    str(f1),
                    str(f2),
                    str(f3),
                ],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=20,
            )
            (out_classes / ".ready").write_text("ok\n", encoding="utf-8")
            if not cache_dir.exists():
                try:
                    os.replace(str(out_classes), str(cache_dir))
                except OSError:
                    if not marker_file.is_file():
                        shutil.copytree(str(out_classes), str(cache_dir), dirs_exist_ok=True)
            return str(cache_dir) if marker_file.is_file() else None
        finally:
            shutil.rmtree(str(build_dir), ignore_errors=True)
    except Exception as exc:
        LOGGER.warning("Failed to build XData deterministic web overrides: %s", exc)
        return None


def _worker_xdata(payload: Dict[str, Any]) -> Dict[str, Any]:
    for p in (str(EXPERIMENTS_DIR), str(REPO_DIR / "sql-execution-tester"), str(REPO_DIR / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)

    sqlglot = importlib.import_module("sqlglot")

    schema_ddl = payload["schema_ddl"]
    gold_sql = payload["gold_sql"]
    pred_sql = payload["pred_sql"]
    sample_sql = payload.get("sample_sql") or ""
    timeout_s = float(payload.get("timeout_s", 30.0))
    pg_cfg = payload["pg_cfg"]
    z3_bin = payload.get("z3_bin") or _find_z3_binary()

    xdata_root, z3_lib_dir, java_cp = _resolve_xdata_runtime_paths()
    det_override_cp = _ensure_xdata_web_override_classes(xdata_root, java_cp)
    use_epsilon_gc = _java_supports_epsilon_gc()
    norm_gold, norm_pred = _normalize_query_pair(schema_ddl, gold_sql, pred_sql)

    with tempfile.TemporaryDirectory(prefix="lasso_xd_") as tmpdir:
        cp_override = os.path.join(tmpdir, "cp_override")
        os.makedirs(os.path.join(cp_override, "util"), exist_ok=True)
        home_dir = os.path.join(tmpdir, "home")
        os.makedirs(home_dir, exist_ok=True)

        base_props_candidates = [
            xdata_root / "XData" / "util" / "XData.properties",
            xdata_root / "bin" / "util" / "XData.properties",
        ]
        base_lines: List[str] = []
        for cand in base_props_candidates:
            if cand.is_file():
                base_lines = cand.read_text(encoding="utf-8", errors="replace").splitlines(True)
                break

        overrides = {
            "databaseName": pg_cfg["dbname"],
            "existingDatabaseUser": pg_cfg["user"],
            "existingDatabaseUserPasswd": pg_cfg["password"],
            "testDatabaseUser": pg_cfg["user"],
            "testDatabaseUserPasswd": pg_cfg["password"],
            "databaseIP": pg_cfg["host"],
            "databasePort": str(pg_cfg["port"]),
            "homeDir": home_dir,
            "logFile": os.path.join(tmpdir, "XData.log"),
            "smtsolver": z3_bin,
        }
        prop_lines: List[str] = []
        seen_keys = set()
        for ln in base_lines:
            stripped = ln.strip()
            matched_key = None
            for k in overrides:
                if stripped.startswith(f"{k}=") or stripped.startswith(f"{k} ="):
                    matched_key = k
                    break
            if matched_key:
                prop_lines.append(f"{matched_key}={overrides[matched_key]}\n")
                seen_keys.add(matched_key)
            else:
                prop_lines.append(ln)
        for k, v in overrides.items():
            if k not in seen_keys:
                prop_lines.append(f"{k}={v}\n")

        props_out = os.path.join(cp_override, "util", "XData.properties")
        with open(props_out, "w", encoding="utf-8") as pf:
            pf.writelines(prop_lines)

        effective_cp = (
            f"{cp_override}:{det_override_cp}:{java_cp}"
            if det_override_cp
            else f"{cp_override}:{java_cp}"
        )

        # Fair timing: exclude interpreter startup, imports and harness-only
        # property/temp-dir setup; include XData's own schema preparation, SQL
        # translation and generation runs (execution testing excluded).
        t_prep_start = time.perf_counter()
        _emit_worker_marker("tool_start")

        pg_ddl = _prepare_xdata_postgres_ddl(schema_ddl, sqlglot)
        clean_sample_sql = _strip_sql_comments(sample_sql)
        clean_gold_sql = _strip_sql_comments(gold_sql)
        clean_pred_sql = _strip_sql_comments(pred_sql)
        try:
            gold_pg = sqlglot.transpile(clean_gold_sql, read="sqlite", write="postgres")[0]
        except Exception:
            gold_pg = clean_gold_sql
        try:
            pred_pg = sqlglot.transpile(clean_pred_sql, read="sqlite", write="postgres")[0]
        except Exception:
            pred_pg = clean_pred_sql

        ddl_file = os.path.join(tmpdir, "schema.sql")
        smp_file = os.path.join(tmpdir, "sample.sql")
        with open(ddl_file, "w", encoding="utf-8") as f:
            f.write(pg_ddl)
        with open(smp_file, "w", encoding="utf-8") as f:
            f.write(clean_sample_sql)

        prep_sec = time.perf_counter() - t_prep_start

        def _invoke_bridge(query_pg: str, qid: str, rem_timeout: float) -> Tuple[Dict[str, Any], float]:
            q_file = os.path.join(tmpdir, f"query_{qid}.sql")
            out_file = os.path.join(tmpdir, f"out_{qid}.json")
            with open(q_file, "w", encoding="utf-8") as qf:
                qf.write(query_pg)
            j_env = os.environ.copy()
            j_env["LD_LIBRARY_PATH"] = f"{z3_lib_dir}:" + j_env.get("LD_LIBRARY_PATH", "")
            jvm_flags = (
                ["-XX:+UnlockExperimentalVMOptions", "-XX:+UseEpsilonGC", "-Xmx2g"]
                if use_epsilon_gc
                else ["-Xmx2g"]
            )
            cmd = [
                "java",
                *jvm_flags,
                f"-Djava.library.path={z3_lib_dir}",
                "-cp",
                effective_cp,
                "testDataGen.XDataBridge",
                ddl_file,
                smp_file,
                q_file,
                out_file,
                qid,
            ]
            _emit_worker_marker("gen_start")
            t_bridge = time.perf_counter()
            j_proc = subprocess.Popen(
                cmd,
                env=j_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            try:
                stdout_s, stderr_s = j_proc.communicate(timeout=max(1.0, rem_timeout))
                gen_sec = time.perf_counter() - t_bridge
                _emit_worker_marker("gen_end")
                if os.path.isfile(out_file) and os.path.getsize(out_file) > 0:
                    with open(out_file, "r", encoding="utf-8") as of:
                        return json.load(of), gen_sec
                return (
                    {
                        "status": "ERROR",
                        "datasets": [],
                        "error": (stderr_s or stdout_s or f"Exit {j_proc.returncode}")[-240:],
                    },
                    gen_sec,
                )
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(j_proc.pid, signal.SIGKILL)
                except Exception:
                    j_proc.kill()
                try:
                    j_proc.wait(timeout=2.0)
                except Exception:
                    pass
                _emit_worker_marker("gen_end")
                return ({"status": "TIMEOUT", "datasets": []}, rem_timeout)

        # 1. Timed 1-Way XData generation on Reference SQL (excludes execution_test!)
        rem_gold = max(1.0, timeout_s - prep_sec)
        res_gold, gold_gen_sec = _invoke_bridge(gold_pg, "1", rem_gold)
        total_gen_sec = prep_sec + gold_gen_sec
        if res_gold.get("status") == "TIMEOUT" or total_gen_sec >= timeout_s:
            return {"status": "timeout", "time_sec": timeout_s, "verdict": "TIMEOUT", "is_neq": False, "reason": f"Timeout after {timeout_s:.0f}s"}

        # Untimed 1-Way execution_test verification
        verdict = "NO_DATASET"
        is_neq = False
        for ds_item in res_gold.get("datasets") or []:
            ds_sql = ds_item.get("sql") or ""
            if not ds_sql.strip():
                continue
            st, killed = _verify_dataset_neq(
                schema_ddl, ds_sql, norm_gold, norm_pred, already_normalized=True
            )
            if verdict == "NO_DATASET" or not st.startswith("ERROR"):
                verdict = st
            if killed:
                verdict = st
                is_neq = True
                break

        # 2. Timed 2-Way XData generation on Candidate SQL if unrefuted (excludes execution_test!)
        if not is_neq and total_gen_sec < timeout_s - 0.5:
            res_pred, pred_gen_sec = _invoke_bridge(pred_pg, "2", timeout_s - total_gen_sec)
            total_gen_sec += pred_gen_sec
            if res_pred.get("status") == "TIMEOUT" or total_gen_sec >= timeout_s:
                return {"status": "timeout", "time_sec": timeout_s, "verdict": "TIMEOUT", "is_neq": False, "reason": f"Timeout after {timeout_s:.0f}s"}
            if res_gold.get("status") == "ERROR" and res_pred.get("status") == "ERROR":
                return {
                    "status": "error",
                    "time_sec": None,
                    "verdict": "TOOL_ERROR",
                    "is_neq": False,
                    "reason": str(res_gold.get("error") or "XData error")[:200],
                }
            # Untimed 2-Way execution_test verification
            for ds_item in res_pred.get("datasets") or []:
                ds_sql = ds_item.get("sql") or ""
                if not ds_sql.strip():
                    continue
                st, killed = _verify_dataset_neq(
                    schema_ddl, ds_sql, norm_gold, norm_pred, already_normalized=True
                )
                if verdict == "NO_DATASET" or not st.startswith("ERROR"):
                    verdict = st
                if killed:
                    verdict = st
                    is_neq = True
                    break
        elif res_gold.get("status") == "ERROR":
            return {
                "status": "error",
                "time_sec": None,
                "verdict": "TOOL_ERROR",
                "is_neq": False,
                "reason": str(res_gold.get("error") or "XData error")[:200],
            }

        return {"status": "completed", "time_sec": total_gen_sec, "verdict": verdict, "is_neq": is_neq}


def _cli_worker_main(tool_id: str) -> int:
    try:
        raw_in = sys.stdin.read()
        payload = json.loads(raw_in) if raw_in.strip() else {}
        dispatch = {
            "sqlwitness": _worker_sqlwitness,
            "parseval": _worker_parseval,
            "polygon": _worker_polygon,
            "spotit": _worker_spotit,
            "xdata": _worker_xdata,
        }
        fn = dispatch.get(tool_id)
        if fn is None:
            out = {"status": "error", "time_sec": None, "reason": f"Unsupported worker: {tool_id}"}
        else:
            out = fn(payload)
    except Exception as exc:
        out = {"status": "error", "time_sec": None, "reason": str(exc)[:240]}

    sys.stdout.write(f"{WORKER_JSON_PREFIX}{json.dumps(out, ensure_ascii=False)}\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        sys.exit(_cli_worker_main(sys.argv[2].strip().lower()))
