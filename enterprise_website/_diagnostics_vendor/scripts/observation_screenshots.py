#!/usr/bin/env python3
"""Screenshot upload for `POST /observations/{id}/screenshot` (Wire Contract v1, additive).

The HUD posts a base64 PNG (or a tier-5 placeholder without one). This module validates it, writes
`.diagnostics/screenshots/<OBS-id>-<n>.png` and keeps a `screenshots[]` summary (max 5, newest last)
on the catalog entry. Image bytes are never echoed into responses or logs. Standard library only.
"""

import base64
import binascii
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any

import observation_fetch as fetch
import observation_store as store

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PNG_BYTES = 5 * 1024 * 1024
MAX_BODY_BYTES = 8 * 1024 * 1024  # base64 inflates by 4/3, plus the JSON envelope
MAX_SCREENSHOTS = 5
MAX_FAILURES = 10
MAX_TEXT = 200
SHOT_DIR = "screenshots"
_ID_RE = re.compile(r"^OBS-\d+$")
Result = tuple[int, dict[str, Any]]


class UploadError(Exception):
    """A rejected upload: carries the HTTP status and wire error code."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


def _err(status: int, code: str, message: str) -> Result:
    return status, {"error": code, "message": message}


def _decode_png(raw: Any) -> bytes:
    """Return PNG bytes or raise :class:`UploadError`. Accepts a bare base64 string or a `data:image/png;base64,` URL."""
    if not isinstance(raw, str) or not raw:
        raise UploadError(400, "invalid_record", "png must be a non-empty base64 string")
    b64 = raw.split(",", 1)[1] if raw.startswith("data:") and "," in raw else raw
    try:
        data = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise UploadError(400, "invalid_record", "png is not valid base64")
    if not data.startswith(PNG_MAGIC):
        raise UploadError(415, "unsupported_media_type", "png must be a PNG image")
    if len(data) > MAX_PNG_BYTES:
        raise UploadError(413, "payload_too_large", f"png exceeds {MAX_PNG_BYTES} bytes")
    return data


def _image_bytes(payload: dict[str, Any]) -> tuple[bytes | None, str]:
    """Image bytes and extension from `png` (base64) or `fetch_url` (tier 3); `(None, "png")` for a placeholder."""
    if payload.get("png") is not None:
        return _decode_png(payload["png"]), "png"
    if payload.get("fetch_url") is not None:
        try:
            return fetch.fetch_image(payload["fetch_url"])
        except fetch.FetchError as exc:
            raise UploadError(exc.status, exc.code, str(exc))
    return None, "png"


def _num(value: Any, default: float = 0) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _meta(payload: dict[str, Any]) -> dict[str, Any]:
    """Clean, bounded metadata (`tier`, `size`, `dpr`, `failures`, plus rect/tag/capture_failed)."""
    tier = payload.get("tier")
    size = payload.get("size") if isinstance(payload.get("size"), dict) else None
    rect = payload.get("rect") if isinstance(payload.get("rect"), dict) else None
    fails = payload.get("failures") if isinstance(payload.get("failures"), list) else []
    meta: dict[str, Any] = {
        "tier": tier if isinstance(tier, int) and 1 <= tier <= 5 else 5,
        "size": {"w": int(_num(size.get("w"))), "h": int(_num(size.get("h")))} if size else None,
        "dpr": _num(payload.get("dpr"), 1),
        "failures": [str(f)[:MAX_TEXT] for f in fails[:MAX_FAILURES]],
        "tag": str(payload.get("tag") or "")[:40],
        "rect": {k: int(_num(rect.get(k))) for k in ("x", "y", "w", "h")} if rect else None,
    }
    if payload.get("capture_failed"):
        meta["capture_failed"] = str(payload["capture_failed"])[:MAX_TEXT]
    return meta


def _next_n(shots: list[dict[str, Any]], folder: Path, obs_id: str) -> int:
    used = [int(m.group(1)) for p in folder.glob(f"{obs_id}-*.*") if (m := re.fullmatch(rf"{obs_id}-(\d+)\.(?:png|jpg|gif|webp)", p.name))]
    used += [int(s.get("n") or 0) for s in shots]
    return max(used, default=0) + 1


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _drop_oldest(workspace: Path, shots: list[dict[str, Any]]) -> None:
    while len(shots) > MAX_SCREENSHOTS:
        old = shots.pop(0)
        if old.get("path"):
            (Path(workspace) / old["path"]).unlink(missing_ok=True)


def attach(workspace: Path, id_or_fp: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Store one screenshot for an observation and return its summary. Raises KeyError, ValueError or UploadError."""
    catalog = store.load_catalog(workspace)
    entry = store.observation_queries.find_entry(catalog, id_or_fp)
    if entry is None:
        raise KeyError(id_or_fp)
    obs_id = str(entry.get("id") or "")
    if not _ID_RE.match(obs_id):
        raise ValueError(f"unsafe observation id {obs_id!r}")
    if payload.get("no_evict") is True and len(entry.get("screenshots") or []) >= MAX_SCREENSHOTS:
        # Agent captures (OBS-017) refuse instead of dropping the oldest shot; checked before any tier 3 download.
        raise UploadError(409, "shot_cap", f"{obs_id} already has {MAX_SCREENSHOTS} shots; no_evict refuses to drop one")
    meta = _meta(payload)
    data, ext = _image_bytes(payload)
    if payload.get("fetch_url") is not None:
        meta["tier"] = 3
    shots = entry.setdefault("screenshots", [])
    folder = store._diag(workspace) / SHOT_DIR
    n = _next_n(shots, folder, obs_id)
    summary: dict[str, Any] = {"n": n, "path": None, "bytes": 0, "ts": datetime.now(timezone.utc).isoformat(), **meta}
    if data is not None:
        folder.mkdir(parents=True, exist_ok=True)
        rel = f".diagnostics/{SHOT_DIR}/{obs_id}-{n}.{ext}"
        _write_atomic(Path(workspace) / rel, data)
        summary.update(path=rel, bytes=len(data))
    shots.append(summary)
    _drop_oldest(workspace, shots)
    store.save_catalog(workspace, catalog)
    return summary


def _unlink_inside_shots(workspace: Path, rel: str | None) -> None:
    """Delete a stored image, but only if it resolves inside `.diagnostics/screenshots/` (the catalog is plain JSON on disk)."""
    if not rel:
        return
    folder = (store._diag(workspace) / SHOT_DIR).resolve()
    target = (Path(workspace) / rel).resolve()
    if folder in target.parents:
        target.unlink(missing_ok=True)


def remove(workspace: Path, id_or_fp: str, n: int) -> dict[str, Any]:
    """Remove shot `n` (entry and file) from an observation. Raises KeyError for an unknown observation or `n`."""
    catalog = store.load_catalog(workspace)
    entry = store.observation_queries.find_entry(catalog, id_or_fp)
    if entry is None:
        raise KeyError(id_or_fp)
    shots = entry.get("screenshots") or []
    shot = next((s for s in shots if s.get("n") == n), None)
    if shot is None:
        raise KeyError(f"{id_or_fp} screenshot {n}")
    entry["screenshots"] = [s for s in shots if s is not shot]
    store.save_catalog(workspace, catalog)
    _unlink_inside_shots(workspace, shot.get("path"))
    return {"deleted": True, "id": entry["id"], "n": n}


def delete_route(workspace: Path, rest: str) -> Result | None:
    """Handle `DELETE /observations/<rest>` when `rest` is `<id>/screenshot/<n>`; `None` when it is some other route."""
    m = re.fullmatch(r"([^/]+)/screenshot/([^/]+)", rest)
    if m is None:
        return None
    if not m.group(2).isdigit():
        return _err(404, "not_found", "no such screenshot")
    try:
        return 200, remove(workspace, m.group(1), int(m.group(2)))
    except KeyError:
        return _err(404, "not_found", "no such observation or screenshot")


def upload(workspace: Path, id_or_fp: str, body: bytes, headers: dict[str, str]) -> Result:
    """Handle the route: validate media type and size, parse JSON, store, answer `(status, payload)`."""
    if not headers.get("content-type", "").lower().startswith("application/json"):
        return _err(415, "unsupported_media_type", "Content-Type must be application/json")
    if len(body) > MAX_BODY_BYTES:
        return _err(413, "payload_too_large", f"body exceeds {MAX_BODY_BYTES} bytes")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _err(400, "invalid_json", "body is not valid JSON")
    if not isinstance(payload, dict):
        return _err(400, "invalid_record", "body must be a JSON object")
    try:
        return 201, attach(workspace, id_or_fp, payload)
    except KeyError:
        return _err(404, "not_found", "no such observation")
    except UploadError as exc:
        return _err(exc.status, exc.code, str(exc))
    except ValueError as exc:
        return _err(400, "invalid_record", str(exc))
