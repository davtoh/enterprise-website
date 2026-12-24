"""Reference offline-first SQLite cache (TrackerDB) and delta-sync client for edge nodes.

Implements documentation/INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md with zero Django
dependencies so davtoh/intelligent-tracker daemons can run it standalone.
"""

from datetime import datetime, timezone as dt_timezone
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid

from ._edge_db_schema import (
    _SCHEMA_STATEMENTS,
    _UPSERT_WHITELIST_SQL,
    cosine_similarity,
    evaluate_clearance,
    find_best_cosine_match,
    normalize_plate,
    pack_embedding,
    row_to_access_payload,
    unpack_embedding,
    whitelist_item_to_tuple,
)

__all__ = [
    "TrackerDB",
    "EdgeSyncClient",
    "normalize_plate",
    "pack_embedding",
    "unpack_embedding",
    "cosine_similarity",
    "evaluate_clearance",
]


class TrackerDB:
    """Embedded SQLite offline cache and transactional outbox for edge vision nodes."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        with self._conn:
            for statement in _SCHEMA_STATEMENTS:
                self._conn.execute(statement)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "TrackerDB":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def get_sync_state(self, site_id: int) -> dict[str, Any] | None:
        """Return stored sync checkpoint metadata for the given site_id."""
        row = self._conn.execute(
            "SELECT * FROM tracker_sync_state WHERE site_id = ?", (site_id,)
        ).fetchone()
        return dict(row) if row else None

    def apply_whitelist_delta(
        self,
        site_id: int,
        site_code: str,
        payload: dict[str, Any],
        etag: str = "",
    ) -> dict[str, int]:
        """Atomically purge revoked IDs, upsert active credentials, and update checkpoint."""
        revoked_ids = [int(cid) for cid in payload.get("revoked_ids", [])]
        whitelist = payload.get("whitelist", [])
        server_time = payload.get("server_time") or datetime.now(dt_timezone.utc).isoformat()
        next_etag = etag or (f'"{payload["version_hash"]}"' if payload.get("version_hash") else "")
        with self._conn:
            if revoked_ids:
                placeholders = ",".join("?" for _ in revoked_ids)
                self._conn.execute(
                    f"DELETE FROM local_whitelist WHERE contact_id IN ({placeholders})",
                    revoked_ids,
                )
            for item in whitelist:
                self._conn.execute(_UPSERT_WHITELIST_SQL, whitelist_item_to_tuple(item, server_time))
            active_count = self._conn.execute("SELECT COUNT(*) FROM local_whitelist").fetchone()[0]
            self._conn.execute(
                """INSERT INTO tracker_sync_state (
                    site_id, site_code, last_etag, last_sync_timestamp, active_whitelist_count
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(site_id) DO UPDATE SET
                    site_code=excluded.site_code, last_etag=excluded.last_etag,
                    last_sync_timestamp=excluded.last_sync_timestamp,
                    active_whitelist_count=excluded.active_whitelist_count""",
                (site_id, site_code or payload.get("site_code") or "", next_etag, server_time, active_count),
            )
        return {"upserted": len(whitelist), "purged": len(revoked_ids), "active_count": active_count}

    def authorize_offline(
        self,
        plate_str: str | None = None,
        face_embedding: list[float] | None = None,
        tag_str: str | None = None,
        *,
        threshold: float = 0.68,
        now_ts: int | None = None,
    ) -> dict[str, Any]:
        """Evaluate offline gate access using normalized ANPR plate, RFID tag, or cosine similarity."""
        current_ts = int(time.time()) if now_ts is None else int(now_ts)
        if plate_str:
            row = self._conn.execute(
                "SELECT * FROM local_whitelist WHERE license_plate_norm = ?",
                (normalize_plate(plate_str),),
            ).fetchone()
            if row:
                return evaluate_clearance(dict(row), current_ts)
        if tag_str:
            row = self._conn.execute(
                "SELECT * FROM local_whitelist WHERE security_tag = ?",
                (tag_str.strip(),),
            ).fetchone()
            if row:
                return evaluate_clearance(dict(row), current_ts)
        if face_embedding:
            best_match, similarity = find_best_cosine_match(self._conn, face_embedding, threshold=threshold)
            if best_match:
                decision = evaluate_clearance(best_match, current_ts)
                decision["similarity"] = round(similarity, 4)
                return decision
        return {"access_granted": False, "denial_reason": "Unrecognized"}

    def enqueue_access_event(self, event: dict[str, Any]) -> str:
        """Persist an offline gate access event into offline_access_queue and return queue_id."""
        queue_id = str(event.get("queue_id") or uuid.uuid4())
        timestamp = event.get("timestamp") or datetime.now(dt_timezone.utc).isoformat()
        metadata_json = json.dumps(event.get("metadata") or {})
        with self._conn:
            self._conn.execute(
                """INSERT OR REPLACE INTO offline_access_queue (
                    queue_id, contact_id, site_id, camera_id, direction,
                    verification_method, recognized_identifier, confidence,
                    access_granted, denial_reason, timestamp, snapshot_base64,
                    metadata_json, sync_status, retry_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 0)""",
                (
                    queue_id, event.get("contact_id"), int(event["site_id"]),
                    str(event["camera_id"]), event.get("direction", "ENTRY"),
                    event.get("verification_method", "face"),
                    event.get("recognized_identifier", ""), event.get("confidence"),
                    1 if event.get("access_granted", True) else 0,
                    event.get("denial_reason", ""), timestamp,
                    event.get("snapshot_base64"), metadata_json,
                ),
            )
        return queue_id

    def get_pending_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """Fetch pending outbox payloads ready for Hub synchronization."""
        rows = self._conn.execute(
            "SELECT * FROM offline_access_queue WHERE sync_status = 'PENDING' ORDER BY created_at LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [row_to_access_payload(row) for row in rows]

    def mark_event_status(self, queue_id: str, status: str) -> None:
        """Update outbox sync_status ('SYNCED' or 'FAILED'), incrementing retry_count on failure."""
        increment = 1 if status == "FAILED" else 0
        with self._conn:
            self._conn.execute(
                "UPDATE offline_access_queue SET sync_status = ?, retry_count = retry_count + ? WHERE queue_id = ?",
                (status, increment, queue_id),
            )


def _default_http_request(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
    """Minimal stdlib HTTP transport returning (status_code, headers_dict, body_bytes)."""
    req = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except HTTPError as err:
        return err.code, dict(err.headers.items()) if err.headers else {}, err.read()


class EdgeSyncClient:
    """HTTP delta-sync and outbox flush client backed by TrackerDB and timestamped HMAC."""

    def __init__(
        self,
        db: TrackerDB,
        hub_base_url: str,
        secret_key: str,
        site_id: int,
        site_code: str = "",
        timeout: float = 5.0,
        http_get: Callable[[str, dict[str, str], float], tuple[int, dict[str, str], bytes]] | None = None,
        http_post: Callable[[str, bytes, dict[str, str], float], tuple[int, dict[str, str], bytes]] | None = None,
    ):
        self.db = db
        self.hub_base_url = hub_base_url.rstrip("/")
        self.secret_key = secret_key
        self.site_id = int(site_id)
        self.site_code = site_code
        self.timeout = timeout
        self._http_get = http_get or (lambda u, h, t: _default_http_request("GET", u, h, None, t))
        self._http_post = http_post or (lambda u, b, h, t: _default_http_request("POST", u, h, b, t))

    def _sign_headers(self, payload_bytes: bytes, extra: dict[str, str] | None = None) -> dict[str, str]:
        ts_val = datetime.now(dt_timezone.utc).isoformat()
        canonical = f"{ts_val}.".encode("utf-8") + payload_bytes
        digest = hmac.new(self.secret_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
        headers = {
            "X-Tracker-Timestamp": ts_val,
            "X-Tracker-Signature": f"sha256={digest}",
        }
        if extra:
            headers.update(extra)
        return headers

    def sync_whitelist(self) -> dict[str, Any]:
        """Poll Hub whitelist delta API with ETag If-None-Match and apply changes atomically."""
        query = f"site_id={self.site_id}"
        url = f"{self.hub_base_url}/api/v1/security/whitelist/?{query}"
        state = self.db.get_sync_state(self.site_id)
        extra = {"If-None-Match": state["last_etag"]} if (state and state.get("last_etag")) else {}
        status_code, resp_headers, body = self._http_get(
            url, self._sign_headers(query.encode("utf-8"), extra), self.timeout
        )
        if status_code == 304:
            return {"status": 304, "not_modified": True, "upserted": 0, "purged": 0}
        if status_code != 200:
            return {"status": status_code, "not_modified": False, "error": f"Unexpected HTTP {status_code}"}
        payload = json.loads(body.decode("utf-8"))
        etag = next((v for k, v in resp_headers.items() if k.lower() == "etag"), "")
        counts = self.db.apply_whitelist_delta(self.site_id, self.site_code, payload, etag=etag)
        return {"status": 200, "not_modified": False, **counts}

    def flush_outbox(self, limit: int = 100) -> dict[str, int]:
        """Flush PENDING offline_access_queue rows to POST /api/v1/security/access/ idempotently."""
        url = f"{self.hub_base_url}/api/v1/security/access/"
        synced = 0
        failed = 0
        for payload in self.db.get_pending_events(limit=limit):
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers = self._sign_headers(body, {"Content-Type": "application/json"})
            try:
                status_code, _, _ = self._http_post(url, body, headers, self.timeout)
            except Exception:
                status_code = 0
            if status_code in (200, 201):
                self.db.mark_event_status(payload["queue_id"], "SYNCED")
                synced += 1
            else:
                self.db.mark_event_status(payload["queue_id"], "FAILED")
                failed += 1
        return {"synced": synced, "failed": failed}
