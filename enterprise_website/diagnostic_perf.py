"""Optional read-only server performance payload for ``GET /api/diagnostics/perf``.

Returns compact process, database, and Celery status metrics with zero secrets,
connection strings, SQL text, or PII.
"""

import json
import time

_PROCESS_START_MONOTONIC = time.monotonic()
CONTRACT_HEADER = "X-Diagnostics-Contract"
CONTRACT_VERSION = "1"


def _collect_db_metrics(debug: bool) -> dict:
    try:
        from django.db import connection

        metrics = {"vendor": str(getattr(connection, "vendor", "unknown"))}
        if debug:
            queries = getattr(connection, "queries", None) or []
            total_ms = 0.0
            for q in queries:
                try:
                    total_ms += float(q.get("time", 0.0)) * 1000.0
                except (TypeError, ValueError):
                    continue
            metrics["query_count"] = len(queries)
            metrics["query_time_ms"] = round(total_ms, 2)
        return metrics
    except Exception:
        return {"vendor": "unavailable"}


def _collect_celery_metrics() -> tuple[bool, dict]:
    try:
        from django.conf import settings

        debug = bool(getattr(settings, "DEBUG", False))
        broker_url = getattr(settings, "CELERY_BROKER_URL", "")
        always_eager = bool(getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False))
        return debug, {"configured": bool(str(broker_url or "").strip()), "always_eager": always_eager}
    except Exception:
        return False, {"configured": False, "always_eager": False}


def collect_server_perf() -> dict:
    """Return a compact, secret-free snapshot of local server metrics."""
    debug, celery = _collect_celery_metrics()
    return {
        "ts": round(time.time(), 3),
        "uptime_s": round(max(0.0, time.monotonic() - _PROCESS_START_MONOTONIC), 2),
        "db": _collect_db_metrics(debug),
        "celery": celery,
    }


def handle_perf_request() -> tuple[int, dict[str, str], bytes]:
    """Return a Wire Contract v1 ``(status, headers, body)`` tuple for ``GET /perf``."""
    headers = {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
        CONTRACT_HEADER: CONTRACT_VERSION,
    }
    payload = json.dumps(collect_server_perf(), separators=(",", ":")).encode("utf-8")
    return 200, headers, payload
