"""Pure-stdlib SQLite schema DDL, embedding math, and clearance helpers for TrackerDB."""

from datetime import datetime, timezone as dt_timezone
import json
import math
import re
import sqlite3
import struct
from typing import Any

_SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS tracker_sync_state (
        site_id INTEGER PRIMARY KEY,
        site_code TEXT NOT NULL,
        last_etag TEXT,
        last_sync_timestamp TEXT,
        active_whitelist_count INTEGER DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS local_whitelist (
        contact_id INTEGER PRIMARY KEY,
        full_name TEXT NOT NULL,
        security_clearance TEXT NOT NULL,
        security_tag TEXT,
        license_plate TEXT,
        license_plate_norm TEXT,
        valid_from INTEGER,
        valid_until INTEGER,
        is_banned INTEGER DEFAULT 0,
        face_embedding_blob BLOB,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_whitelist_plate ON local_whitelist(license_plate_norm)",
    "CREATE INDEX IF NOT EXISTS idx_whitelist_tag ON local_whitelist(security_tag)",
    "CREATE INDEX IF NOT EXISTS idx_whitelist_validity ON local_whitelist(valid_from, valid_until, is_banned)",
    """CREATE TABLE IF NOT EXISTS offline_access_queue (
        queue_id TEXT PRIMARY KEY,
        contact_id INTEGER,
        site_id INTEGER NOT NULL,
        camera_id TEXT NOT NULL,
        direction TEXT NOT NULL,
        verification_method TEXT NOT NULL,
        recognized_identifier TEXT,
        confidence REAL,
        access_granted INTEGER NOT NULL,
        denial_reason TEXT,
        timestamp TEXT NOT NULL,
        snapshot_base64 TEXT,
        metadata_json TEXT,
        sync_status TEXT DEFAULT 'PENDING',
        retry_count INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_queue_pending ON offline_access_queue(sync_status)",
)

_UPSERT_WHITELIST_SQL = """
    INSERT INTO local_whitelist (
        contact_id, full_name, security_clearance, security_tag,
        license_plate, license_plate_norm, valid_from, valid_until,
        is_banned, face_embedding_blob, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(contact_id) DO UPDATE SET
        full_name=excluded.full_name,
        security_clearance=excluded.security_clearance,
        security_tag=excluded.security_tag,
        license_plate=excluded.license_plate,
        license_plate_norm=excluded.license_plate_norm,
        valid_from=excluded.valid_from,
        valid_until=excluded.valid_until,
        is_banned=excluded.is_banned,
        face_embedding_blob=excluded.face_embedding_blob,
        updated_at=excluded.updated_at
"""


def normalize_plate(plate_str: str | None) -> str:
    """Normalize a vehicle license plate to uppercase alphanumeric characters."""
    if not plate_str:
        return ""
    return re.sub(r"[^A-Z0-9]", "", plate_str.upper())


def pack_embedding(vector: list[float] | None) -> bytes | None:
    """Serialize a float embedding vector into little-endian float32 bytes."""
    if not vector:
        return None
    return struct.pack(f"<{len(vector)}f", *(float(v) for v in vector))


def unpack_embedding(blob: bytes | None) -> list[float]:
    """Deserialize little-endian float32 bytes back into a Python float list."""
    if not blob or len(blob) % 4 != 0:
        return []
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length float vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def to_unix_epoch(value: int | float | str | None) -> int | None:
    """Convert ISO-8601 string or numeric timestamp to UTC Unix epoch seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value) if math.isfinite(float(value)) else None
    raw = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return int(parsed.timestamp())


def evaluate_clearance(contact: dict[str, Any], now_ts: int) -> dict[str, Any]:
    """Evaluate cached contact clearance against ban flag and validity window."""
    if contact.get("is_banned") or contact.get("security_clearance") == "BANNED":
        return {"access_granted": False, "denial_reason": "Banned Entity", "contact": contact}
    valid_from = contact.get("valid_from")
    if valid_from and now_ts < int(valid_from):
        return {"access_granted": False, "denial_reason": "Pass Not Yet Active", "contact": contact}
    valid_until = contact.get("valid_until")
    if valid_until and now_ts > int(valid_until):
        return {"access_granted": False, "denial_reason": "Pass Expired", "contact": contact}
    return {"access_granted": True, "denial_reason": "", "contact": contact}


def find_best_cosine_match(
    conn: sqlite3.Connection,
    face_embedding: list[float],
    threshold: float = 0.68,
) -> tuple[dict[str, Any] | None, float]:
    """Scan cached face embeddings and return the best match meeting threshold."""
    rows = conn.execute(
        "SELECT * FROM local_whitelist WHERE face_embedding_blob IS NOT NULL"
    ).fetchall()
    best_record: dict[str, Any] | None = None
    best_sim = -1.0
    for row in rows:
        sim = cosine_similarity(face_embedding, unpack_embedding(row["face_embedding_blob"]))
        if sim >= threshold and sim > best_sim:
            best_sim = sim
            best_record = dict(row)
    return best_record, max(0.0, best_sim)


def row_to_access_payload(row: sqlite3.Row) -> dict[str, Any]:
    """Convert an offline_access_queue row into the Hub POST /api/v1/security/access/ schema."""
    metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
    payload: dict[str, Any] = {
        "queue_id": row["queue_id"],
        "site_id": row["site_id"],
        "camera_id": row["camera_id"],
        "direction": row["direction"],
        "verification_method": row["verification_method"],
        "confidence": row["confidence"],
        "access_granted": bool(row["access_granted"]),
        "denial_reason": row["denial_reason"] or "",
        "timestamp": row["timestamp"],
        "metadata": metadata,
    }
    if row["contact_id"] is not None:
        payload["contact_id"] = row["contact_id"]
    if row["snapshot_base64"]:
        payload["snapshot_base64"] = row["snapshot_base64"]
    if row["verification_method"] == "plate" and row["recognized_identifier"]:
        payload["license_plate"] = row["recognized_identifier"]
    elif row["verification_method"] == "tag" and row["recognized_identifier"]:
        payload["security_tag"] = row["recognized_identifier"]
    return payload


def whitelist_item_to_tuple(item: dict[str, Any], server_time: str) -> tuple[Any, ...]:
    """Map a Hub whitelist item dict to the local_whitelist SQL upsert tuple."""
    plate = item.get("license_plate") or ""
    norm_plate = item.get("normalized_license_plate") or normalize_plate(plate)
    clearance = item.get("security_clearance") or "VISITOR"
    is_banned = 1 if (item.get("is_banned") or clearance == "BANNED") else 0
    return (
        int(item["contact_id"]),
        item.get("full_name") or "",
        clearance,
        item.get("security_tag") or "",
        plate,
        norm_plate,
        to_unix_epoch(item.get("valid_from")),
        to_unix_epoch(item.get("valid_until")),
        is_banned,
        pack_embedding(item.get("face_embedding_vector")),
        item.get("updated_at") or server_time,
    )
