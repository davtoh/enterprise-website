from datetime import timedelta
from pathlib import Path
import sqlite3
import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from crm.models import Contact, SecurityClearance
from intelligent_tracker_hub.edge_sync import (
    EdgeSyncClient,
    TrackerDB,
    cosine_similarity,
    normalize_plate,
    pack_embedding,
    unpack_embedding,
)
from intelligent_tracker_hub.models import Camera, CameraStatus, VisitorAccessLog
from intelligent_tracker_hub.security import get_tracker_secret_key


def _make_django_transports(django_client):
    """Wrap Django test client as EdgeSyncClient HTTP transport callables."""
    def http_get(url: str, headers: dict[str, str], _timeout: float):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        meta = {f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()}
        resp = django_client.get(path, **meta)
        return resp.status_code, dict(resp.items()), resp.content

    def http_post(url: str, body: bytes, headers: dict[str, str], _timeout: float):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        meta = {
            f"HTTP_{k.upper().replace('-', '_')}": v
            for k, v in headers.items()
            if k.lower() != "content-type"
        }
        resp = django_client.post(path, data=body, content_type="application/json", **meta)
        return resp.status_code, dict(resp.items()), resp.content

    return http_get, http_post


def _unit_vec(idx: int, dim: int = 512) -> list[float]:
    vec = [0.0] * dim
    vec[idx] = 1.0
    return vec


def test_tracker_db_schema_matches_spec(tmp_path: Path):
    """Creates all 3 spec tables and 4 indexes in an isolated SQLite DB."""
    db_file = tmp_path / "nested" / "tracker_db.sqlite3"
    with TrackerDB(db_file):
        pass
    assert db_file.exists()
    with sqlite3.connect(str(db_file)) as conn:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        indexes = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
    assert {"tracker_sync_state", "local_whitelist", "offline_access_queue"} <= tables
    assert {
        "idx_whitelist_plate",
        "idx_whitelist_tag",
        "idx_whitelist_validity",
        "idx_queue_pending",
    } <= indexes


def test_embedding_and_plate_helpers():
    """Validates plate normalization, float32 pack/unpack round-trip, and cosine bounds."""
    assert normalize_plate(" tx-999 / vip ") == "TX999VIP"
    assert normalize_plate(None) == ""
    vec = [0.25, -0.5, 0.75] + [0.0] * 509
    blob = pack_embedding(vec)
    assert blob is not None and len(blob) == 512 * 4
    restored = unpack_embedding(blob)
    assert len(restored) == 512
    assert pytest.approx(restored[0], rel=1e-6) == 0.25
    assert pytest.approx(cosine_similarity(_unit_vec(0), _unit_vec(0))) == 1.0
    assert pytest.approx(cosine_similarity(_unit_vec(0), _unit_vec(1))) == 0.0
    assert cosine_similarity([], [1.0]) == 0.0


def test_tracker_db_offline_authorization_rules(tmp_path: Path):
    """Verifies ANPR, tag, 512-d cosine matching, ban flag, and validity windows."""
    now_ts = 1_800_000_000
    vip_vec = _unit_vec(5)
    payload = {
        "server_time": "2026-12-20T12:00:00+00:00",
        "revoked_ids": [],
        "whitelist": [
            {
                "contact_id": 1, "full_name": "VIP Guest", "security_clearance": "VIP",
                "security_tag": "TAG-VIP-1", "license_plate": "TX-101-A",
                "valid_from": now_ts - 60, "valid_until": now_ts + 3600,
                "is_banned": False, "face_embedding_vector": vip_vec,
            },
            {
                "contact_id": 2, "full_name": "Banned User", "security_clearance": "BANNED",
                "license_plate": "BAN-000", "is_banned": True,
            },
            {
                "contact_id": 3, "full_name": "Future Pass", "security_clearance": "VISITOR",
                "license_plate": "FUT-202", "valid_from": now_ts + 600,
            },
            {
                "contact_id": 4, "full_name": "Expired Pass", "security_clearance": "CONTRACTOR",
                "license_plate": "EXP-303", "valid_until": now_ts - 10,
            },
        ],
    }
    with TrackerDB(tmp_path / "auth.sqlite3") as db:
        counts = db.apply_whitelist_delta(1, "HQ", payload, etag='"v1"')
        assert counts == {"upserted": 4, "purged": 0, "active_count": 4}
        assert db.authorize_offline(plate_str="tx 101-a", now_ts=now_ts)["access_granted"] is True
        assert db.authorize_offline(tag_str="TAG-VIP-1", now_ts=now_ts)["access_granted"] is True
        face_ok = db.authorize_offline(face_embedding=vip_vec, now_ts=now_ts)
        assert face_ok["access_granted"] is True and face_ok["similarity"] >= 0.99
        assert db.authorize_offline(face_embedding=_unit_vec(9), now_ts=now_ts)["denial_reason"] == "Unrecognized"
        assert db.authorize_offline(plate_str="BAN-000", now_ts=now_ts)["denial_reason"] == "Banned Entity"
        assert db.authorize_offline(plate_str="FUT-202", now_ts=now_ts)["denial_reason"] == "Pass Not Yet Active"
        assert db.authorize_offline(plate_str="EXP-303", now_ts=now_ts)["denial_reason"] == "Pass Expired"


@pytest.mark.django_db
def test_tracker_db_etag_delta_sync_and_revocation(client, test_location, test_contacts, tmp_path: Path):
    """End-to-end ETag 200 -> 304 -> revocation purge between EdgeSyncClient and Hub API."""
    http_get, http_post = _make_django_transports(client)
    with TrackerDB(tmp_path / "sync.sqlite3") as db:
        sync_client = EdgeSyncClient(
            db=db,
            hub_base_url="http://hub.example.test",
            secret_key=get_tracker_secret_key(),
            site_id=test_location.id,
            site_code=test_location.code,
            http_get=http_get,
            http_post=http_post,
        )
        first = sync_client.sync_whitelist()
        assert first["status"] == 200 and first["not_modified"] is False
        assert first["active_count"] >= 1
        state = db.get_sync_state(test_location.id)
        assert state is not None and state["last_etag"].startswith('"')

        second = sync_client.sync_whitelist()
        assert second == {"status": 304, "not_modified": True, "upserted": 0, "purged": 0}

        Contact.objects.filter(pk=test_contacts[0].pk).update(
            security_clearance=SecurityClearance.BANNED,
            updated_at=timezone.now() + timedelta(seconds=5),
        )
        third = sync_client.sync_whitelist()
        assert third["status"] == 200 and third["purged"] >= 1
        decision = db.authorize_offline(plate_str=test_contacts[0].license_plate)
        assert decision["access_granted"] is False
        assert decision["denial_reason"] in ("Banned Entity", "Unrecognized")


@pytest.mark.django_db
def test_tracker_db_outbox_flush_syncs_to_hub(client, test_location, test_contacts, tmp_path: Path):
    """Flushes queued access events to Hub API and marks them SYNCED."""
    http_get, http_post = _make_django_transports(client)
    with TrackerDB(tmp_path / "outbox.sqlite3") as db:
        qid = db.enqueue_access_event(
            {
                "queue_id": "offline-q-001", "contact_id": test_contacts[0].id,
                "site_id": test_location.id, "camera_id": "cam-edge-gate-01",
                "direction": "ENTRY", "verification_method": "face",
                "confidence": 0.94, "access_granted": True,
            }
        )
        sync_client = EdgeSyncClient(
            db=db, hub_base_url="http://hub.example.test", secret_key=get_tracker_secret_key(),
            site_id=test_location.id, http_get=http_get, http_post=http_post,
        )
        assert sync_client.flush_outbox() == {"synced": 1, "failed": 0}
        assert db.get_pending_events() == []
        assert VisitorAccessLog.objects.filter(metadata__queue_id=qid).count() == 1


def test_tracker_db_outbox_retry_accounting(tmp_path: Path):
    """Marks unreachable Hub deliveries FAILED and increments retry_count."""
    with TrackerDB(tmp_path / "outbox_fail.sqlite3") as db:
        fail_qid = db.enqueue_access_event(
            {
                "queue_id": "offline-q-fail", "site_id": 1,
                "camera_id": "cam-edge-gate-01", "direction": "EXIT",
                "verification_method": "plate",
            }
        )
        offline_client = EdgeSyncClient(
            db=db, hub_base_url="http://hub.example.test", secret_key="k",
            site_id=1, http_post=lambda *_args: (503, {}, b""),
        )
        assert offline_client.flush_outbox() == {"synced": 0, "failed": 1}
        assert db.get_pending_events() == []
        row = db._conn.execute(
            "SELECT sync_status, retry_count FROM offline_access_queue WHERE queue_id = ?",
            (fail_qid,),
        ).fetchone()
        assert row["sync_status"] == "FAILED" and row["retry_count"] == 1


@pytest.mark.django_db
def test_camera_upsert_view_crud_and_validation(client, auth_user, test_location):
    """CameraUpsertView requires auth, creates/updates cameras, and blocks unsafe URLs."""
    url = reverse("intelligent_tracker_hub:camera_upsert")
    assert client.post(url, {"camera_id": "cam-unauth", "name": "Nope"}).status_code == 302
    assert not Camera.objects.filter(camera_id="cam-unauth").exists()

    client.force_login(auth_user)
    with override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.10.55"]):
        resp = client.post(
            url,
            {
                "camera_id": "cam-modal-01", "name": "South Gate",
                "stream_url": "http://192.168.10.55:8000/live/south/",
                "site_id": test_location.id, "fps": "25",
                "resolution": "2560x1440", "status": CameraStatus.ONLINE,
            },
        )
    assert resp.status_code == 302 and resp["Location"].endswith("#camera=cam-modal-01")
    cam = Camera.objects.get(camera_id="cam-modal-01")
    assert cam.name == "South Gate" and cam.fps == 25 and cam.site_id == test_location.id

    client.post(
        url,
        {"camera_id": "cam-modal-01", "name": "Renamed", "stream_url": "mock://",
         "fps": "999", "status": CameraStatus.DEGRADED},
    )
    cam.refresh_from_db()
    assert cam.name == "Renamed" and cam.fps == 120 and cam.status == CameraStatus.DEGRADED
    client.post(url, {"camera_id": "cam-bad-url", "name": "Bad", "stream_url": "javascript:alert(1)"})
    client.post(url, {"camera_id": "cam-meta-url", "name": "Meta", "stream_url": "http://169.254.169.254/"})
    assert not Camera.objects.filter(camera_id__in=["cam-bad-url", "cam-meta-url"]).exists()


@pytest.mark.django_db
def test_soc_dashboard_dom_ids_and_zero_inline_styles(client, auth_user, test_location):
    """Preserves required SOC DOM IDs, renders camera modal, and removes inline style attrs."""
    Camera.objects.create(
        camera_id="cam-hud-01",
        name="HUD Gate",
        site=test_location,
        stream_url="mock://",
        status=CameraStatus.ONLINE,
        last_heartbeat=timezone.now(),
    )
    client.force_login(auth_user)
    resp = client.get(reverse("intelligent_tracker_hub:dashboard"))
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    for dom_id in (
        "siteFilterForm",
        "btnAudioChime",
        "videoMatrixContainer",
        "tile-cam-hud-01",
        "stream-img-cam-hud-01",
        "canvas-overlay-cam-hud-01",
        "fps-badge-cam-hud-01",
        "occupancy-badge-cam-hud-01",
        "cameraUpsertModal",
        "soc.css",
    ):
        assert dom_id in html

    hub_dir = Path(__file__).resolve().parents[2] / "intelligent_tracker_hub"
    checked = list((hub_dir / "templates").rglob("*.html")) + [hub_dir / "admin.py"]
    offenders = [str(p.relative_to(hub_dir)) for p in checked if "style=" in p.read_text(encoding="utf-8")]
    assert offenders == []
