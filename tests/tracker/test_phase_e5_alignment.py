from datetime import datetime, timedelta, timezone as dt_timezone
import json
from unittest.mock import MagicMock, patch
import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from intelligent_tracker_hub import models as hub_models
from intelligent_tracker_hub import models_access
from intelligent_tracker_hub.api._telemetry import build_edge_telemetry_url, is_remote_edge_url
from intelligent_tracker_hub.notifications import send_visitor_arrival_notification
from intelligent_tracker_hub.security import (
    WebhookDispatcher,
    calculate_hmac_signature,
    calculate_timestamped_hmac,
    get_tracker_secret_key,
    is_timestamp_within_window,
    parse_tracker_timestamp,
    verify_timestamped_hmac,
)


def test_model_reexport_parity():
    """models.py re-exports access/audit models with identical class objects and app_label."""
    for name in ("SecurityAuditLog", "AccessDirection", "VerificationMethod", "VisitorAccessLog"):
        assert getattr(hub_models, name) is getattr(models_access, name)
    assert hub_models.SecurityAuditLog._meta.app_label == "intelligent_tracker_hub"
    assert hub_models.VisitorAccessLog._meta.app_label == "intelligent_tracker_hub"


def test_parse_tracker_timestamp_variants():
    """Supports ISO-8601 Z, offset, naive, and Unix epoch timestamps while rejecting invalid values."""
    iso_z = parse_tracker_timestamp("2026-12-20T12:00:00Z")
    iso_offset = parse_tracker_timestamp("2026-12-20T07:00:00-05:00")
    iso_naive = parse_tracker_timestamp("2026-12-20T12:00:00")
    epoch = parse_tracker_timestamp("1797768000")
    assert iso_z == datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt_timezone.utc)
    assert iso_offset == iso_z
    assert iso_naive == iso_z
    assert epoch is not None and epoch.tzinfo == dt_timezone.utc
    assert parse_tracker_timestamp("") is None
    assert parse_tracker_timestamp("not-a-timestamp") is None
    assert parse_tracker_timestamp("nan") is None
    assert parse_tracker_timestamp("inf") is None


def test_is_timestamp_within_window_boundaries():
    """Accepts timestamps within tolerance window and rejects stale or far-future timestamps."""
    ref = datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt_timezone.utc)
    assert is_timestamp_within_window(ref.isoformat(), 300, now=ref) is True
    assert is_timestamp_within_window((ref - timedelta(seconds=300)).isoformat(), 300, now=ref) is True
    assert is_timestamp_within_window((ref - timedelta(seconds=301)).isoformat(), 300, now=ref) is False
    assert is_timestamp_within_window((ref + timedelta(seconds=301)).isoformat(), 300, now=ref) is False


def test_verify_timestamped_hmac_modes():
    """Validates canonical timestamped HMAC and rejects missing, body-only, stale, or tampered inputs."""
    secret = "e5-unit-test-secret"
    payload = b'{"event_type":"IntrusionAlert"}'
    fresh_ts = timezone.now().astimezone(dt_timezone.utc).isoformat()
    stale_ts = (timezone.now() - timedelta(minutes=15)).astimezone(dt_timezone.utc).isoformat()

    canonical_sig = calculate_timestamped_hmac(payload, fresh_ts, secret=secret)
    body_sig = calculate_hmac_signature(payload, secret=secret)
    stale_sig = calculate_timestamped_hmac(payload, stale_ts, secret=secret)

    assert verify_timestamped_hmac(payload, f"sha256={canonical_sig}", fresh_ts, secret=secret) is True
    assert verify_timestamped_hmac(payload, body_sig, "", secret=secret) is False
    assert verify_timestamped_hmac(payload, body_sig, fresh_ts, secret=secret) is False
    assert verify_timestamped_hmac(payload, stale_sig, stale_ts, secret=secret) is False
    assert verify_timestamped_hmac(b'{"tampered":true}', canonical_sig, fresh_ts, secret=secret) is False


def test_webhook_dispatcher_sign_payload():
    """WebhookDispatcher signs dict, str, and bytes payloads verifiable by verify_timestamped_hmac."""
    secret = "dispatcher-secret-key"
    dispatcher = WebhookDispatcher(secret_key=secret, default_headers={"X-Edge-Node": "edge-01"})

    raw_dict, headers_dict = dispatcher.sign_payload({"camera_id": "cam-01"})
    assert headers_dict["X-Edge-Node"] == "edge-01"
    assert headers_dict["X-Tracker-Signature"].startswith("sha256=")
    assert verify_timestamped_hmac(
        raw_dict, headers_dict["X-Tracker-Signature"], headers_dict["X-Tracker-Timestamp"], secret=secret
    ) is True

    raw_str, headers_str = dispatcher.sign_payload("hello-edge")
    assert raw_str == b"hello-edge"
    assert verify_timestamped_hmac(
        raw_str, headers_str["X-Tracker-Signature"], headers_str["X-Tracker-Timestamp"], secret=secret
    ) is True

    raw_bytes, headers_bytes = dispatcher.sign_payload(b"\x01\x02")
    assert raw_bytes == b"\x01\x02"
    assert verify_timestamped_hmac(
        raw_bytes, headers_bytes["X-Tracker-Signature"], headers_bytes["X-Tracker-Timestamp"], secret=secret
    ) is True


@pytest.mark.django_db
def test_event_webhook_accepts_timestamped_and_rejects_expired(client, test_location):
    """POST /api/v1/security/events/ accepts fresh WebhookDispatcher signature and rejects replay."""
    url = reverse("intelligent_tracker_api:security_event_webhook")
    dispatcher = WebhookDispatcher(secret_key=get_tracker_secret_key())
    payload = {"event_type": "IntrusionAlert", "camera_id": "cam-e5-01", "site_id": test_location.id}

    body, headers = dispatcher.sign_payload(payload)
    resp = client.post(
        url,
        data=body,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=headers["X-Tracker-Timestamp"],
    )
    assert resp.status_code == 201

    stale_ts = (timezone.now() - timedelta(minutes=20)).astimezone(dt_timezone.utc).isoformat()
    stale_body, stale_headers = dispatcher.sign_payload(payload, timestamp=stale_ts)
    stale_resp = client.post(
        url,
        data=stale_body,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=stale_headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=stale_headers["X-Tracker-Timestamp"],
    )
    assert stale_resp.status_code == 401


@pytest.mark.django_db
def test_heartbeat_accepts_timestamped_and_rejects_expired_even_with_raw_key(client, test_location):
    """Heartbeat endpoint enforces replay window when X-Tracker-Timestamp is supplied."""
    url = reverse("intelligent_tracker_api:camera_heartbeat")
    secret = get_tracker_secret_key()
    dispatcher = WebhookDispatcher(secret_key=secret)
    payload = {"camera_id": "cam-e5-hb", "name": "E5 Gate Cam", "site_id": test_location.id}

    body, headers = dispatcher.sign_payload(payload)
    ok_resp = client.post(
        url,
        data=body,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=headers["X-Tracker-Timestamp"],
    )
    assert ok_resp.status_code == 200

    stale_ts = str(int((timezone.now() - timedelta(minutes=15)).timestamp()))
    stale_resp = client.post(
        url,
        data=json.dumps(payload).encode("utf-8"),
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=secret,
        HTTP_X_TRACKER_TIMESTAMP=stale_ts,
    )
    assert stale_resp.status_code == 401


@pytest.mark.django_db
def test_whitelist_and_access_enforce_timestamped_hmac(client, test_location, test_contacts):
    """Whitelist GET and access POST validate X-Tracker-Timestamp when provided."""
    dispatcher = WebhookDispatcher(secret_key=get_tracker_secret_key())
    wl_url = reverse("intelligent_tracker_api:security_whitelist")
    query = f"site_id={test_location.id}".encode("utf-8")
    _, wl_headers = dispatcher.sign_payload(query)

    ok_wl = client.get(
        f"{wl_url}?site_id={test_location.id}",
        HTTP_X_TRACKER_SIGNATURE=wl_headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=wl_headers["X-Tracker-Timestamp"],
    )
    assert ok_wl.status_code == 200

    stale_ts = (timezone.now() - timedelta(minutes=30)).astimezone(dt_timezone.utc).isoformat()
    _, stale_wl_headers = dispatcher.sign_payload(query, timestamp=stale_ts)
    stale_wl = client.get(
        f"{wl_url}?site_id={test_location.id}",
        HTTP_X_TRACKER_SIGNATURE=stale_wl_headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=stale_wl_headers["X-Tracker-Timestamp"],
    )
    assert stale_wl.status_code == 401

    acc_url = reverse("intelligent_tracker_api:security_access")
    acc_body, acc_headers = dispatcher.sign_payload(
        {
            "site_id": test_location.id,
            "camera_id": "cam-e5-gate",
            "direction": "ENTRY",
            "verification_method": "plate",
            "license_plate": "TX-999-VIP",
            "contact_id": test_contacts[0].id,
        }
    )
    ok_acc = client.post(
        acc_url,
        data=acc_body,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=acc_headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=acc_headers["X-Tracker-Timestamp"],
    )
    assert ok_acc.status_code == 201


@pytest.mark.django_db
def test_send_visitor_arrival_notification_helpers(test_location, test_contacts):
    """Notification helper guards empty inputs and dispatches bilingual email."""
    assert send_visitor_arrival_notification(None, None) is False
    access_log = hub_models.VisitorAccessLog.objects.create(
        contact=test_contacts[0],
        site=test_location,
        camera_id="cam-e5-notify",
        direction=hub_models.AccessDirection.ENTRY,
        verification_method=hub_models.VerificationMethod.FACE,
        access_granted=True,
    )
    sent = send_visitor_arrival_notification(test_contacts[0], access_log)
    assert sent is True
    assert len(mail.outbox) == 1
    assert "[ENGLISH]" in mail.outbox[0].body
    assert "[ESPAÑOL]" in mail.outbox[0].body


def test_edge_telemetry_url_validation_and_metadata_guard():
    """Blocks private/mock/metadata targets by default and allows explicitly allowlisted LAN hosts."""
    assert is_remote_edge_url("http://192.168.10.20:8000/live/cam-01/") is False
    assert is_remote_edge_url("mock://") is False
    assert is_remote_edge_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_remote_edge_url("http://metadata.google.internal/computeMetadata/v1/") is False
    with override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.10.20", "edge.local"]):
        assert is_remote_edge_url("http://192.168.10.20:8000/live/cam-01/") is True
        assert is_remote_edge_url("http://169.254.169.254/latest/meta-data/") is False
        assert is_remote_edge_url("http://metadata.google.internal/computeMetadata/v1/") is False
        cam = hub_models.Camera(camera_id="cam-e5-url", stream_url="http://edge.local:8080/stream/1")
        assert build_edge_telemetry_url(cam) == "http://edge.local:8080/api/cameras/cam-e5-url/telemetry"


def _sample_edge_telemetry_payload() -> dict:
    return {
        "fps": 28,
        "resolution": "2560x1440",
        "status": "ONLINE",
        "active_tracks": [
            {
                "id": 7, "bbox": [0.1, 0.2, 0.5, 0.4], "centroid": [0.3, 0.3],
                "ground_pos": [4.2, 1.8], "velocity": [0.2, -0.1], "entity_name": "Alex Rivera",
                "category": "RESTRICTED", "confidence": 0.96, "dwell_time": 11.4,
            }
        ],
        "zones": [{"name": "Loading Dock", "status": "ALARM", "occupancy": 1}],
        "tripwires": [{"name": "North Line", "crossings": 2}],
        "recent_alerts": [{"event_type": "LineCrossAlert", "severity": "HIGH"}],
    }


@pytest.mark.django_db
def test_live_telemetry_proxies_edge_payload(client, auth_user, test_location):
    """Proxies and normalizes upstream edge GET /api/cameras/<id>/telemetry payloads."""
    client.force_login(auth_user)
    hub_models.Camera.objects.create(
        camera_id="cam-e5-edge", name="Edge Rest Cam", site=test_location,
        stream_url="http://192.168.10.20:8000/live/cam-e5-edge/",
        status=hub_models.CameraStatus.ONLINE, last_heartbeat=timezone.now(),
    )
    edge_resp = MagicMock(status_code=200)
    edge_resp.json.return_value = _sample_edge_telemetry_payload()
    url = reverse("intelligent_tracker_api:camera_telemetry_live", kwargs={"camera_id": "cam-e5-edge"})
    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.10.20"]),
        patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=edge_resp) as mock_get,
    ):
        resp = client.get(url)
    assert resp.status_code == 200
    mock_get.assert_called_once_with(
        "http://192.168.10.20:8000/api/cameras/cam-e5-edge/telemetry",
        timeout=1.5,
        allow_redirects=False,
    )
    body = resp.json()
    assert body["source"] == "edge-proxy" and body["fps"] == 28 and body["resolution"] == "2560x1440"
    assert body["tripwires"] == [{"name": "North Line", "crossings": 2}]
    assert body["recent_alerts"] == [{"event_type": "LineCrossAlert", "severity": "HIGH"}]
    track = body["active_tracks"][0]
    assert track["track_id"] == 7 and track["entity_name"] == "Alex Rivera"
    assert track["ground_pos"] == [4.2, 1.8] and track["dwell_seconds"] == 11.4 and track["status"] == "intrusion"


@pytest.mark.django_db
def test_live_telemetry_falls_back_on_timeout_and_mock_param(client, auth_user, test_location):
    """Falls back to synthetic telemetry on upstream timeout or explicit ?mock=1."""
    client.force_login(auth_user)
    hub_models.Camera.objects.create(
        camera_id="cam-e5-fb",
        name="Fallback Cam",
        site=test_location,
        stream_url="http://192.168.10.21:8000/live/cam-e5-fb/",
        status=hub_models.CameraStatus.ONLINE,
    )
    url = reverse("intelligent_tracker_api:camera_telemetry_live", kwargs={"camera_id": "cam-e5-fb"})
    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.10.21"]),
        patch("intelligent_tracker_hub.api.streaming.requests.get", side_effect=TimeoutError("edge down")),
    ):
        resp = client.get(url)
    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "synthetic-mock"
    assert "tripwires" in data and "recent_alerts" in data
    assert data["active_tracks"][0]["ground_pos"] is not None

    with patch("intelligent_tracker_hub.api.streaming.requests.get") as mock_get:
        mock_resp = client.get(f"{url}?mock=1")
    mock_get.assert_not_called()
    assert mock_resp.status_code == 200
    assert mock_resp.json()["source"] == "synthetic-mock"


@pytest.mark.django_db
def test_access_ingest_queue_id_deduplication(client, test_location, test_contacts):
    """Repeated offline outbox flushes sharing queue_id return 200 without duplicates."""
    url = reverse("intelligent_tracker_api:security_access")
    dispatcher = WebhookDispatcher(secret_key=get_tracker_secret_key())
    payload = {
        "queue_id": "outbox-uuid-e5-001",
        "site_id": test_location.id,
        "camera_id": "cam-e5-outbox",
        "contact_id": test_contacts[0].id,
        "direction": "ENTRY",
        "verification_method": "face",
    }
    body1, h1 = dispatcher.sign_payload(payload)
    r1 = client.post(url, data=body1, content_type="application/json",
                     HTTP_X_TRACKER_SIGNATURE=h1["X-Tracker-Signature"],
                     HTTP_X_TRACKER_TIMESTAMP=h1["X-Tracker-Timestamp"])
    assert r1.status_code == 201
    assert len(mail.outbox) == 1

    body2, h2 = dispatcher.sign_payload(payload)
    r2 = client.post(url, data=body2, content_type="application/json",
                     HTTP_X_TRACKER_SIGNATURE=h2["X-Tracker-Signature"],
                     HTTP_X_TRACKER_TIMESTAMP=h2["X-Tracker-Timestamp"])
    assert r2.status_code == 200
    assert r2["X-Idempotent-Replay"] == "true"
    assert r2.json()["deduplicated"] is True
    assert r2.json()["access_id"] == r1.json()["access_id"]
    assert hub_models.VisitorAccessLog.objects.filter(metadata__queue_id="outbox-uuid-e5-001").count() == 1
    assert len(mail.outbox) == 1
