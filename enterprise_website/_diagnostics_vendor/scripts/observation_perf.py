#!/usr/bin/env python3
"""Validation and compact formatting for observation `perf_snapshot` attachments.

Kept separate from `observation_store.py` (349L) and `observation_fields.py` (339L)
so every script remains well under the 350-line budget.
"""

import json
from typing import Any

MAX_PERF_BYTES = 8192
FORBIDDEN_KEYS = frozenset({"value", "password", "authorization", "cookie"})
ALLOWED_PERF_KEYS = frozenset({
    "ts", "source", "label", "window_ms",
    "fps", "fps_avg", "fps_min",
    "long_tasks", "long_task_max_ms", "long_task_total_ms",
    "fetch_p95_ms", "fetch_count", "xhr_p95_ms", "xhr_count",
    "ws_msg_rate", "ws_msg_count",
    "server", "stacks", "db",
})


def _strip_forbidden(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_forbidden(v) for k, v in obj.items() if str(k).lower() not in FORBIDDEN_KEYS}
    if isinstance(obj, list):
        return [_strip_forbidden(item) for item in obj]
    return obj


def normalize_perf_snapshot(raw: Any) -> dict[str, Any] | None:
    """Validate, redact, and size-cap a compact `perf_snapshot` payload."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("perf_snapshot must be a JSON object or null")
    cleaned = {k: _strip_forbidden(v) for k, v in raw.items() if k in ALLOWED_PERF_KEYS}
    if not cleaned:
        raise ValueError("perf_snapshot has no recognized metrics fields")
    encoded = json.dumps(cleaned, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_PERF_BYTES:
        raise ValueError(f"perf_snapshot exceeds {MAX_PERF_BYTES} bytes")
    return cleaned


def format_perf_summary(snap: dict[str, Any] | None) -> str:
    """Format a compact single-line summary for CLI display."""
    if not isinstance(snap, dict) or not snap:
        return ""
    parts: list[str] = []
    fps = snap.get("fps") if snap.get("fps") is not None else snap.get("fps_avg")
    if fps is not None:
        parts.append(f"FPS {fps}")
    if snap.get("long_tasks") is not None:
        lt_ms = snap.get("long_task_total_ms")
        parts.append(f"LT {snap['long_tasks']}" + (f" ({lt_ms}ms)" if lt_ms is not None else ""))
    if snap.get("fetch_p95_ms") is not None:
        parts.append(f"fetch p95 {snap['fetch_p95_ms']}ms")
    if snap.get("xhr_p95_ms") is not None:
        parts.append(f"xhr p95 {snap['xhr_p95_ms']}ms")
    if snap.get("ws_msg_rate") is not None:
        parts.append(f"ws {snap['ws_msg_rate']}/s")
    if isinstance(snap.get("db"), dict) and snap["db"].get("full_scan_count") is not None:
        parts.append(f"db scans {snap['db']['full_scan_count']}")
    return " | ".join(parts) if parts else "perf attached"
