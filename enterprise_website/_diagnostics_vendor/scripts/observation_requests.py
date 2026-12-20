#!/usr/bin/env python3
"""Agent-requested capture queue: the `/capture-requests` routes of Wire Contract v1 (OBS-017).

An agent queues a request, the HUD asks the user, captures with its own code, uploads through the
screenshot route and completes the request. Requests live in `.diagnostics/capture_requests.json`
(the bridges may run in several workers, so nothing is kept in memory) and expire when read.
Limits (D4): one live request, 5 created per minute, refused when the observation has 5 shots.
"""

import contextlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import defect_catalog
import observation_screenshots as shots
import observation_store as store

FILE_NAME = "capture_requests.json"
PREFIX = "/capture-requests"
TTL_S = 120
CLAIM_GRACE_S = 30
RATE_WINDOW_S = 60
RATE_MAX = 5
KEEP_S = 600
MAX_TEXT = 500
LOCK_WAIT_S = 2.0
LIVE = ("pending", "claimed")
OUTCOMES = ("captured", "denied", "failed")
STATUSES = LIVE + OUTCOMES + ("expired", "refused")
ERROR_CODES = ("request_pending", "rate_limited", "shot_cap", "request_closed")
ROUTES = (
    "POST /capture-requests",
    "GET /capture-requests/next",
    "GET /capture-requests/{request_id}",
    "POST /capture-requests/{request_id}/claim",
    "POST /capture-requests/{request_id}/complete",
)
_LOCK = threading.Lock()
_clock = time.time

Result = tuple[int, dict[str, Any]]


def _err(status: int, code: str, message: str, req: dict[str, Any] | None = None) -> Result:
    body: dict[str, Any] = {"error": code, "message": message}
    if req is not None:
        body["request"] = _view(req, _clock())
    return status, body


def _path(ws: Path) -> Path:
    return defect_catalog.ensure_diagnostics_dir(Path(ws)) / FILE_NAME


@contextlib.contextmanager
def _locked(ws: Path):
    """Serialize load-modify-save across threads and worker processes with an exclusive lock file.

    A lock older than LOCK_WAIT_S is taken over: a write holds it for milliseconds, so it was left by a crash.
    """
    lock = _path(ws).with_suffix(".lock")
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        with _LOCK:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                if time.monotonic() > deadline or _lock_age(lock) > LOCK_WAIT_S:
                    lock.unlink(missing_ok=True)
                    continue
        time.sleep(0.005)
    try:
        yield
    finally:
        with _LOCK:
            lock.unlink(missing_ok=True)


def _lock_age(lock: Path) -> float:
    try:
        return time.time() - lock.stat().st_mtime
    except OSError:
        return 0.0


def _load(ws: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(_path(ws).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    reqs = data.get("requests") if isinstance(data, dict) else None
    return [r for r in reqs if isinstance(r, dict) and "request_id" in r] if isinstance(reqs, list) else []


def _save(ws: Path, reqs: list[dict[str, Any]]) -> None:
    """Atomic write; records older than KEEP_S are pruned."""
    now = _clock()
    keep = [r for r in reqs if now - float(r.get("created_at") or 0) < KEEP_S]
    path = _path(ws)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    tmp.write_text(json.dumps({"schema": 1, "requests": keep}, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _expire(r: dict[str, Any], now: float) -> bool:
    """Mark a live request expired once its time is up; True when it changed."""
    status = r.get("status")
    if status not in LIVE:
        return False
    limit = float(r.get("expires_at") or 0) + (CLAIM_GRACE_S if status == "claimed" else 0)
    if now < limit:
        return False
    r["status"] = "expired"
    r["result"] = {"message": "nobody answered in time" if status == "pending" else "the capture did not finish in time"}
    return True


def _refresh(ws: Path, now: float) -> list[dict[str, Any]]:
    reqs = _load(ws)
    if any([_expire(r, now) for r in reqs]):
        _save(ws, reqs)
    return reqs


def _view(r: dict[str, Any], now: float) -> dict[str, Any]:
    out = dict(r)
    grace = CLAIM_GRACE_S if r.get("status") == "claimed" else 0
    out["expires_in"] = round(max(0.0, float(r["expires_at"]) + grace - now), 1) if r.get("status") in LIVE else 0
    return out


def _find(reqs: list[dict[str, Any]], rid: str) -> dict[str, Any] | None:
    return next((r for r in reqs if r.get("request_id") == rid), None)


def _shot_count(entry: dict[str, Any] | None) -> int:
    return len((entry or {}).get("screenshots") or [])


def _text(raw: dict[str, Any], key: str) -> str:
    val = raw.get(key)
    if val is None:
        return ""
    if not isinstance(val, str) or len(val) > MAX_TEXT:
        raise ValueError(f"{key} must be a string of at most {MAX_TEXT} characters")
    return val.strip()


def _picked(entry: dict[str, Any]) -> list[str]:
    sels = [str((e or {}).get("selector") or "").strip() for e in entry.get("elements") or [] if isinstance(e, dict)]
    sels = [s for s in sels if s] or [s for s in [str(entry.get("selector") or "").strip()] if s]
    return sels[: shots.MAX_SCREENSHOTS]


def _parse_create(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("body must be a JSON object")
    want = {"obs_id": _text(raw, "obs_id"), "selector": _text(raw, "selector"), "note": _text(raw, "note")}
    full = raw.get("full", False)
    if not want["obs_id"]:
        raise ValueError("obs_id is required")
    if not isinstance(full, bool):
        raise ValueError("full must be true or false")
    if full and want["selector"]:
        raise ValueError("give selector or full, not both")
    want["full"] = full
    return want


def _new(entry: dict[str, Any], want: dict[str, Any], now: float) -> dict[str, Any]:
    targets = [] if want["full"] else ([want["selector"]] if want["selector"] else _picked(entry))
    if not want["full"] and not targets:
        raise ValueError("the observation has no picked element; give a selector or full")
    return {
        "request_id": "REQ-" + secrets.token_hex(4), "obs_id": entry["id"], "page_path": entry.get("page_path") or "",
        "full": want["full"], "targets": targets, "note": want["note"], "status": "pending",
        "created_at": round(now, 3), "expires_at": round(now + TTL_S, 3), "result": None,
    }


def create(ws: Path, raw: Any) -> Result:
    """Queue one request, enforcing the D4 limits."""
    try:
        want = _parse_create(raw)
    except ValueError as exc:
        return _err(400, "invalid_record", str(exc))
    entry = store.get_observation(ws, want["obs_id"])
    if not entry:
        return _err(404, "not_found", "no such observation")
    with _locked(ws):
        now = _clock()
        reqs = _refresh(ws, now)
        live = next((r for r in reqs if r.get("status") in LIVE), None)
        if live is not None:
            return _err(409, "request_pending", f"{live['request_id']} is still waiting; one request at a time", live)
        if sum(1 for r in reqs if now - float(r.get("created_at") or 0) < RATE_WINDOW_S) >= RATE_MAX:
            return _err(429, "rate_limited", f"at most {RATE_MAX} requests per {RATE_WINDOW_S} s")
        try:
            req = _new(entry, want, now)
        except ValueError as exc:
            return _err(400, "invalid_record", str(exc))
        reqs.append(req)
        if _shot_count(entry) >= shots.MAX_SCREENSHOTS:
            req["status"], req["result"] = "refused", {"message": _cap_message(entry)}
            _save(ws, reqs)
            return _err(409, "shot_cap", req["result"]["message"], req)
        _save(ws, reqs)
        return 201, _view(req, now)


def _cap_message(entry: dict[str, Any]) -> str:
    return f"{entry['id']} already has {shots.MAX_SCREENSHOTS} shots; an agent capture never deletes one"


def next_pending(ws: Path) -> Result:
    """The oldest pending request, for the HUD to show; `request: null` when there is none."""
    with _locked(ws):
        now = _clock()
        pend = [r for r in _refresh(ws, now) if r.get("status") == "pending"]
    return 200, {"request": _view(pend[0], now) if pend else None}


def get_one(ws: Path, rid: str) -> Result:
    with _locked(ws):
        now = _clock()
        req = _find(_refresh(ws, now), rid)
    return (200, _view(req, now)) if req else _err(404, "not_found", "no such capture request")


def claim(ws: Path, rid: str) -> Result:
    """The user allowed it: take the request for this tab, re-checking the shot cap."""
    with _locked(ws):
        now = _clock()
        reqs = _refresh(ws, now)
        req = _find(reqs, rid)
        if req is None:
            return _err(404, "not_found", "no such capture request")
        if req.get("status") != "pending":
            return _err(409, "request_closed", f"{rid} is {req.get('status')}", req)
        entry = store.get_observation(ws, req["obs_id"])
        if not entry or _shot_count(entry) >= shots.MAX_SCREENSHOTS:
            msg = _cap_message(entry) if entry else "the observation no longer exists"
            req["status"], req["result"] = "refused", {"message": msg}
            _save(ws, reqs)
            return _err(409, "shot_cap", msg, req)
        req["status"], req["claimed_at"] = "claimed", round(now, 3)
        _save(ws, reqs)
        return 200, _view(req, now)


def _result(outcome: str, raw: dict[str, Any]) -> dict[str, Any]:
    if outcome != "captured":
        return {"message": _text(raw, "message") or ("the user denied it" if outcome == "denied" else "capture failed")}
    shot = raw.get("shot")
    n = shot.get("n") if isinstance(shot, dict) else None
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ValueError("captured needs shot {n, tier} with n a positive integer")
    tier = shot.get("tier")
    clean_tier = tier if isinstance(tier, int) and not isinstance(tier, bool) and 1 <= tier <= 5 else None
    return {"n": n, "tier": clean_tier, "message": _text(raw, "message")}


def complete(ws: Path, rid: str, raw: Any) -> Result:
    """Record the outcome: captured (after a claim), denied or failed."""
    outcome = raw.get("outcome") if isinstance(raw, dict) else None
    if outcome not in OUTCOMES:
        return _err(400, "invalid_record", f"outcome must be one of {', '.join(OUTCOMES)}")
    try:
        result = _result(outcome, raw)
    except ValueError as exc:
        return _err(400, "invalid_record", str(exc))
    with _locked(ws):
        now = _clock()
        reqs = _refresh(ws, now)
        req = _find(reqs, rid)
        if req is None:
            return _err(404, "not_found", "no such capture request")
        if req.get("status") not in LIVE or (outcome == "captured" and req.get("status") != "claimed"):
            return _err(409, "request_closed", f"{rid} is {req.get('status')}", req)
        req["status"], req["result"], req["completed_at"] = outcome, result, round(now, 3)
        _save(ws, reqs)
        return 200, _view(req, now)


def _read_json(body: bytes, hdrs: dict[str, str]) -> tuple[Any, Result | None]:
    if not hdrs.get("content-type", "").lower().startswith("application/json"):
        return None, _err(415, "unsupported_media_type", "Content-Type must be application/json")
    if len(body) > store.MAX_RECORD_BYTES:
        return None, _err(413, "payload_too_large", f"body exceeds {store.MAX_RECORD_BYTES} bytes")
    try:
        return json.loads(body.decode("utf-8") or "{}"), None
    except (ValueError, UnicodeDecodeError):
        return None, _err(400, "invalid_json", "body is not valid JSON")


def route(method: str, path: str, body: bytes, hdrs: dict[str, str], ws: Path) -> Result | None:
    """Answer a `/capture-requests` route; `None` for any other path."""
    if path != PREFIX and not path.startswith(PREFIX + "/"):
        return None
    parts = [p for p in path[len(PREFIX):].split("/") if p]
    if method == "GET":
        if parts == ["next"]:
            return next_pending(ws)
        return get_one(ws, parts[0]) if len(parts) == 1 else _err(404, "not_found", "unknown route")
    if method != "POST" or len(parts) not in (0, 2) or (parts and parts[1] not in ("claim", "complete")):
        return _err(404, "not_found", "unknown route")
    if parts and parts[1] == "claim":
        return claim(ws, parts[0])
    raw, bad = _read_json(body, hdrs)
    if bad is not None:
        return bad
    return create(ws, raw) if not parts else complete(ws, parts[0], raw)
