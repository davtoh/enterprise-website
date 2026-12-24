"""Trace attachment (`traces[]`) normalization and patch ops for observation records."""

from typing import Any

MAX_TRACES = 10


def normalize_traces(value: Any, max_timeline: int = 50) -> list[dict[str, Any]]:
    """Validate the append-only `traces[]` attachment list (OBS-109); newest last, capped at MAX_TRACES."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("traces must be an array")
    out: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            raise ValueError("each trace must be an object")
        rid = str(raw.get("recording_id") or "").strip()
        tl = raw.get("timeline")
        win = raw.get("window")
        if not rid:
            raise ValueError("each trace needs a recording_id")
        if win is not None and not isinstance(win, dict):
            raise ValueError("trace window must be an object or null")
        out = [t for t in out if t["recording_id"] != rid]
        out.append({"recording_id": rid, "window": win, "timeline": list(tl)[-max_timeline:] if isinstance(tl, list) else []})
    return out[-MAX_TRACES:]


def apply_trace_ops(entry: dict[str, Any], clean: dict[str, Any], max_timeline: int = 50) -> None:
    """OBS-109: server-side `add_trace` (append) / `remove_trace` (by recording_id) on `traces[]`.

    A legacy entry with only `recording_id`/`timeline` is seeded into `traces[]` first, so appending never loses it.
    """
    if "traces" in clean:
        entry["traces"] = normalize_traces(clean["traces"], max_timeline)
        sync_primary_trace(entry)
    if "add_trace" not in clean and "remove_trace" not in clean:
        return
    traces = entry.get("traces")
    if traces is None:
        legacy = entry.get("recording_id")
        traces = [{"recording_id": legacy, "window": entry.get("window"), "timeline": list(entry.get("timeline") or [])}] if legacy else []
    if "add_trace" in clean:
        traces = normalize_traces(list(traces) + [clean["add_trace"]], max_timeline)
    if "remove_trace" in clean:
        gone = str(clean["remove_trace"] or "")
        traces = [t for t in traces if t["recording_id"] != gone]
    entry["traces"] = traces
    sync_primary_trace(entry)


def sync_primary_trace(entry: dict[str, Any]) -> None:
    """Mirror the newest `traces[]` item onto legacy recording_id/window/timeline (back-compat for readers)."""
    traces = entry.get("traces") or []
    last = traces[-1] if traces else None
    entry["recording_id"] = last["recording_id"] if last else None
    entry["window"] = last["window"] if last else None
    entry["timeline"] = list(last["timeline"]) if last else []


def hydrate_traces(rec: dict[str, Any], max_timeline: int = 50) -> None:
    """Normalize `rec["traces"]`, seeding it from legacy `recording_id`/`window`/`timeline` when absent."""
    if rec.get("traces") is not None:
        rec["traces"] = normalize_traces(rec["traces"], max_timeline)
    elif rec.get("recording_id"):
        legacy = {"recording_id": rec["recording_id"], "window": rec.get("window"), "timeline": rec.get("timeline")}
        rec["traces"] = normalize_traces([legacy], max_timeline)
    else:
        rec["traces"] = []
    if rec["traces"]:
        sync_primary_trace(rec)


def _sync_traces_from_legacy(entry: dict[str, Any], clean: dict[str, Any], prev_rid: Any, max_timeline: int) -> None:
    """Keep `traces[]` in step when legacy `recording_id`/`window`/`timeline` are patched directly."""
    if not any(k in clean for k in ("recording_id", "window", "timeline")):
        return
    if any(k in clean for k in ("traces", "add_trace", "remove_trace")):
        return
    traces = list(entry.get("traces") or [])
    if traces and traces[-1]["recording_id"] == prev_rid:
        traces.pop()
    rid = entry.get("recording_id")
    if rid:
        traces = normalize_traces(
            traces + [{"recording_id": rid, "window": entry.get("window"), "timeline": entry.get("timeline")}], max_timeline
        )
    entry["traces"] = traces
