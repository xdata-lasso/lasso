from __future__ import annotations

import atexit
import hashlib
import json
import os
import socket
import sqlite3
import threading
import time
from typing import Any, Dict, Optional
import urllib.error
import urllib.request

from .config import CACHE_DIR, DEFAULT_MAX_OUTPUT_TOKENS, DEFAULT_MODEL, DEFAULT_THINKING

_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"


def _normalize_model(model: str) -> str:
    model = (model or DEFAULT_MODEL).strip()
    if model.startswith("models/"):
        model = model[len("models/") :]
    return model


def _extract_text(res_obj: Dict[str, Any]) -> str:
    """Extract only non-thought model output parts; never leak unfinished thoughts as SQL."""
    candidates = res_obj.get("candidates", []) or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts", []) or []
    non_thought = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
    return "\n".join(non_thought).strip()


def _extract_usage(res_obj: Dict[str, Any]) -> Dict[str, int]:
    usage = res_obj.get("usageMetadata", {}) if isinstance(res_obj, dict) else {}
    prompt_tokens = int(usage.get("promptTokenCount", 0) or 0)
    candidates_tokens = int(usage.get("candidatesTokenCount", 0) or 0)
    thoughts_tokens = int(usage.get("thoughtsTokenCount", 0) or 0)
    total_tokens = int(usage.get("totalTokenCount", 0) or 0)
    if total_tokens == 0 and (prompt_tokens or candidates_tokens or thoughts_tokens):
        total_tokens = prompt_tokens + candidates_tokens + thoughts_tokens
    elif thoughts_tokens == 0 and total_tokens > (prompt_tokens + candidates_tokens):
        thoughts_tokens = total_tokens - prompt_tokens - candidates_tokens
    return {
        "prompt_tokens": prompt_tokens,
        "candidates_tokens": candidates_tokens,
        "thoughts_tokens": thoughts_tokens,
        "total_tokens": total_tokens,
    }


def _hash_payload(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class LLMCache:
    """Thread-safe SQLite cache keyed by deterministic prompt parameters."""

    def __init__(self, path: Optional[str] = None):
        self.path = path or str(CACHE_DIR / "llm.sqlite")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self._init()
        atexit.register(self.close)

    def _init(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_cache (
                    cache_key TEXT PRIMARY KEY,
                    model TEXT,
                    response_text TEXT,
                    usage_json TEXT,
                    latency_s REAL,
                    finish_reason TEXT,
                    created_at REAL
                )
                """
            )
            # Purge any truncated MAX_TOKENS entries that should never have been cached.
            self._conn.execute(
                "DELETE FROM llm_cache WHERE UPPER(COALESCE(finish_reason, '')) = 'MAX_TOKENS'"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def get(self, *keys: str) -> Optional[Dict[str, Any]]:
        valid_keys = [k for k in keys if k]
        if not valid_keys:
            return None
        placeholders = ",".join("?" for _ in valid_keys)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT cache_key, response_text, usage_json, latency_s, finish_reason "
                f"FROM llm_cache WHERE cache_key IN ({placeholders})",
                tuple(valid_keys),
            ).fetchall()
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

    def put(self, key: str, model: str, result: Dict[str, Any]) -> None:
        if (result.get("finish_reason") or "").upper() == "MAX_TOKENS":
            return
        if not (result.get("text") or "").strip():
            return
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO llm_cache
                (cache_key, model, response_text, usage_json, latency_s, finish_reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    model,
                    result["text"],
                    json.dumps(result["usage"]),
                    float(result.get("latency_s", 0.0)),
                    result.get("finish_reason"),
                    time.time(),
                ),
            )
            self._conn.commit()


class GeminiClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_path: Optional[str] = None,
        timeout_s: int = 180,
        max_retries: int = 5,
    ):
        self.api_key = (
            (api_key or "").strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )
        self.cache = LLMCache(cache_path)
        self.timeout_s = timeout_s
        self.max_retries = max_retries

    def generate(
        self,
        prompt: str,
        model: str = DEFAULT_MODEL,
        thinking: Optional[str] = DEFAULT_THINKING,
        temperature: float = 0.0,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> Dict[str, Any]:
        model = _normalize_model(model)
        thinking = (thinking or "NONE").strip().upper()

        canonical_key = _hash_payload(
            {
                "model": model,
                "thinking": thinking,
                "temperature": temperature,
                "prompt": prompt,
            }
        )
        legacy_key = _hash_payload(
            {
                "model": model,
                "thinking": thinking,
                "temperature": temperature,
                "max_output_tokens": max_output_tokens,
                "prompt": prompt,
            }
        )

        cached = self.cache.get(canonical_key, legacy_key)
        if cached is not None:
            cached["model"] = model
            return cached

        if not self.api_key:
            raise RuntimeError(
                "No Gemini API key (and prompt not in cache). "
                "Pass --api-key or set GEMINI_API_KEY / GOOGLE_API_KEY."
            )

        current_max = max_output_tokens
        last_error: Optional[str] = None
        for attempt in range(self.max_retries):
            payload: Dict[str, Any] = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": current_max,
                },
            }
            if thinking and thinking not in ("NONE", "OFF", ""):
                payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": thinking}

            url = _ENDPOINT.format(model=model, key=self.api_key)
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Server-Timeout": str(self.timeout_s)},
                method="POST",
            )
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    data = json.load(resp)
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                last_error = f"HTTP {exc.code}: {body[:1000]}"
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries - 1:
                    time.sleep(min(30.0, 2.0**attempt))
                    continue
                raise RuntimeError(last_error) from exc
            except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries - 1:
                    time.sleep(min(30.0, 2.0**attempt))
                    continue
                raise RuntimeError(last_error) from exc

            latency = time.perf_counter() - started
            text = _extract_text(data)
            finish_reason = (data.get("candidates") or [{}])[0].get("finishReason")

            if text and (finish_reason or "").upper() != "MAX_TOKENS":
                result = {
                    "text": text,
                    "usage": _extract_usage(data),
                    "latency_s": latency,
                    "finish_reason": finish_reason,
                    "cached": False,
                    "model": model,
                }
                self.cache.put(canonical_key, model, result)
                return result

            last_error = f"incomplete/empty response (finishReason={finish_reason})"
            if (finish_reason or "").upper() == "MAX_TOKENS" and current_max < 65536:
                current_max = min(65536, current_max * 2)
                continue
            if text:
                # Hit 65536 ceiling with text present: return without poisoning cache
                return {
                    "text": text,
                    "usage": _extract_usage(data),
                    "latency_s": latency,
                    "finish_reason": finish_reason,
                    "cached": False,
                    "model": model,
                }
            if attempt < self.max_retries - 1:
                time.sleep(min(10.0, 2.0**attempt))
                continue
            raise RuntimeError(last_error)

        raise RuntimeError(last_error or "Gemini request failed")
