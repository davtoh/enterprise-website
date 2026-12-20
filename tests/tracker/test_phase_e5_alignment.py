from datetime import datetime, timedelta, timezone as dt_timezone
import json
import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from intelligent_tracker_hub import models as hub_models
from intelligent_tracker_hub import models_access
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
    """Validates canonical timestamped, legacy body-only, and rejects expired replays or tampering."""
    secret = "e5-unit-test-secret"
    payload = b'{"event_type":"IntrusionAlert"}'
    fresh_ts = timezone.now().astimezone(dt_timezone.utc).isoformat()
    stale_ts = (timezone.now() - timedelta(minutes=15)).astimezone(dt_timezone.utc).isoformat()

    canonical_sig = calculate_timestamped_hmac(payload, fresh_ts, secret=secret)
    body_sig = calculate_hmac_signature(payload, secret=secret)
    stale_sig = calculate_timestamped_hmac(payload, stale_ts, secret=secret)

    assert verify_timestamped_hmac(payload, f"sha256={canonical_sig}", fresh_ts, secret=secret) is True
    assert verify_timestamped_hmac(payload, body_sig, "", secret=secret) is True
    assert verify_timestamped_hmac(payload, body_sig, fresh_ts, secret=secret) is True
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
