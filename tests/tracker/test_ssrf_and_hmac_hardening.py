"""Regression tests for fail-closed HMAC, replay defense, upload validation, and SSRF guards."""

from datetime import timedelta, timezone as dt_timezone
import hashlib
import importlib
import json
import socket
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from intelligent_tracker_hub.api._ssrf import is_safe_outbound_url
from intelligent_tracker_hub.api.video_streaming import _download_remote_video, _stream_remote_edge
from intelligent_tracker_hub.security import (
    WebhookDispatcher,
    calculate_hmac_signature,
    calculate_timestamped_hmac,
    get_tracker_secret_key,
    verify_timestamped_hmac,
)

User = get_user_model()


def _sign_upload(file_bytes: bytes, *, event_id: str = "", title: str = "", secret: str, ts: str | None = None):
    digest = hashlib.sha256(file_bytes).hexdigest()
    payload = f"{event_id}:{title}:{digest}".encode("utf-8")
    ts_val = ts or timezone.now().astimezone(dt_timezone.utc).isoformat()
    sig = calculate_timestamped_hmac(payload, ts_val, secret=secret)
    return f"sha256={sig}", ts_val


def test_integrations_secret_key_fails_closed_without_hardcoded_fallback():
    """When env and keys.json omit INTELLIGENT_TRACKER_SECRET_KEY, default is empty string."""
    import os
    import enterprise_website.settings.base as base_settings
    import enterprise_website.settings.integrations as integrations_settings

    original_env = os.environ.get("INTELLIGENT_TRACKER_SECRET_KEY")
    filtered_keys = {k: v for k, v in base_settings.KEYS.items() if k != "INTELLIGENT_TRACKER_SECRET_KEY"}
    try:
        os.environ.pop("INTELLIGENT_TRACKER_SECRET_KEY", None)
        with patch.dict(base_settings.KEYS, filtered_keys, clear=True):
            reloaded = importlib.reload(integrations_settings)
            assert reloaded.INTELLIGENT_TRACKER_SECRET_KEY == ""
    finally:
        if original_env is None:
            os.environ.pop("INTELLIGENT_TRACKER_SECRET_KEY", None)
        else:
            os.environ["INTELLIGENT_TRACKER_SECRET_KEY"] = original_env
        importlib.reload(integrations_settings)


@pytest.mark.django_db
def test_empty_secret_fails_closed_across_hmac_endpoints(client, test_location):
    """All HMAC-authenticated edge endpoints reject requests when secret key is empty."""
    with override_settings(INTELLIGENT_TRACKER_SECRET_KEY=""):
        assert get_tracker_secret_key() == ""
        fresh_ts = timezone.now().astimezone(dt_timezone.utc).isoformat()
        empty_sig = calculate_timestamped_hmac(b"", fresh_ts, secret="")

        wl_url = reverse("intelligent_tracker_api:security_whitelist")
        assert client.get(
            wl_url,
            HTTP_X_TRACKER_SIGNATURE=f"sha256={empty_sig}",
            HTTP_X_TRACKER_TIMESTAMP=fresh_ts,
        ).status_code == 401

        for name, body in (
            ("intelligent_tracker_api:security_event_webhook", {"event_type": "IntrusionAlert", "camera_id": "c1"}),
            ("intelligent_tracker_api:camera_heartbeat", {"camera_id": "c1"}),
            ("intelligent_tracker_api:security_access", {"camera_id": "c1", "site_id": test_location.id}),
            ("intelligent_tracker_api:video_gallery_register", {"title": "Clip", "source_url": "https://example.com/a.mp4"}),
        ):
            raw = json.dumps(body).encode("utf-8")
            sig = calculate_timestamped_hmac(raw, fresh_ts, secret="")
            resp = client.post(
                reverse(name),
                data=raw,
                content_type="application/json",
                HTTP_X_TRACKER_SIGNATURE=f"sha256={sig}",
                HTTP_X_TRACKER_TIMESTAMP=fresh_ts,
            )
            assert resp.status_code == 401, f"Expected 401 for {name}"


@pytest.mark.django_db
def test_hmac_rejects_missing_timestamp_raw_secret_and_empty_body_replay(client, test_location):
    """Whitelist sync rejects body-only, raw secret, stale timestamp, and empty-body query replays."""
    secret = "hardening-test-secret-001"
    with override_settings(INTELLIGENT_TRACKER_SECRET_KEY=secret):
        fresh_ts = timezone.now().astimezone(dt_timezone.utc).isoformat()
        stale_ts = (timezone.now() - timedelta(minutes=10)).astimezone(dt_timezone.utc).isoformat()
        payload = b'{"camera_id":"cam-1"}'
        body_sig = calculate_hmac_signature(payload, secret=secret)
        assert verify_timestamped_hmac(payload, body_sig, "", secret=secret) is False
        assert verify_timestamped_hmac(payload, body_sig, fresh_ts, secret=secret) is False

        wl_url = reverse("intelligent_tracker_api:security_whitelist")
        query = f"site_id={test_location.id}"
        empty_ts_sig = calculate_timestamped_hmac(b"", fresh_ts, secret=secret)
        assert client.get(f"{wl_url}?{query}", HTTP_X_TRACKER_SIGNATURE=secret).status_code == 401
        assert client.get(
            f"{wl_url}?{query}",
            HTTP_X_TRACKER_SIGNATURE=calculate_hmac_signature(query.encode("utf-8"), secret=secret),
        ).status_code == 401
        assert client.get(
            f"{wl_url}?{query}",
            HTTP_X_TRACKER_SIGNATURE=f"sha256={empty_ts_sig}",
            HTTP_X_TRACKER_TIMESTAMP=fresh_ts,
        ).status_code == 401
        _, stale_headers = WebhookDispatcher(secret_key=secret).sign_payload(query.encode("utf-8"), timestamp=stale_ts)
        assert client.get(
            f"{wl_url}?{query}",
            HTTP_X_TRACKER_SIGNATURE=stale_headers["X-Tracker-Signature"],
            HTTP_X_TRACKER_TIMESTAMP=stale_headers["X-Tracker-Timestamp"],
        ).status_code == 401


@pytest.mark.django_db
def test_access_and_heartbeat_reject_raw_secret_and_missing_timestamp(client, test_location):
    """Access ingest and camera heartbeat reject raw shared secret and missing timestamp headers."""
    secret = "hardening-test-secret-002"
    with override_settings(INTELLIGENT_TRACKER_SECRET_KEY=secret):
        for name, body in (
            ("intelligent_tracker_api:camera_heartbeat", {"camera_id": "cam-reject-1"}),
            ("intelligent_tracker_api:security_access", {"camera_id": "cam-reject-1", "site_id": test_location.id}),
        ):
            raw = json.dumps(body).encode("utf-8")
            url = reverse(name)
            assert client.post(url, data=raw, content_type="application/json", HTTP_X_TRACKER_SIGNATURE=secret).status_code == 401
            assert client.post(
                url,
                data=raw,
                content_type="application/json",
                HTTP_X_TRACKER_SIGNATURE=calculate_hmac_signature(raw, secret=secret),
            ).status_code == 401


@pytest.mark.django_db
def test_video_upload_auth_and_hmac(client, test_location):
    """Upload enforces staff/HMAC auth, blocks raw secret and non-staff, and checks file digest."""
    url = reverse("intelligent_tracker_api:video_gallery_upload")
    secret = "upload-secret-key-999"
    non_staff = User.objects.create_user(username="nonstaff_up", email="ns@example.com", password="ValidPassword123!")
    with override_settings(INTELLIGENT_TRACKER_SECRET_KEY=secret):
        sample = lambda name="clip.mp4", data=b"VALID_VIDEO_BYTES": SimpleUploadedFile(name, data, content_type="video/mp4")
        assert client.post(url, {"file": sample()}, format="multipart").status_code == 401
        assert client.post(url, {"file": sample()}, format="multipart", HTTP_X_TRACKER_SIGNATURE=secret).status_code == 401

        client.force_login(non_staff)
        assert client.post(url, {"file": sample()}, format="multipart").status_code == 403

        client.logout()
        payload_bytes = b"VALID_EDGE_MP4_STREAM_PAYLOAD"
        sig, ts = _sign_upload(payload_bytes, title="Edge Clip", secret=secret)
        ok_hmac = client.post(
            url,
            {"file": sample("edge.mp4", payload_bytes), "title": "Edge Clip", "site_code": test_location.code},
            format="multipart",
            HTTP_X_TRACKER_SIGNATURE=sig,
            HTTP_X_TRACKER_TIMESTAMP=ts,
        )
        assert ok_hmac.status_code == 201
        bad_hmac = client.post(
            url,
            {"file": sample("edge.mp4", b"TAMPERED_BYTES"), "title": "Edge Clip"},
            format="multipart",
            HTTP_X_TRACKER_SIGNATURE=sig,
            HTTP_X_TRACKER_TIMESTAMP=ts,
        )
        assert bad_hmac.status_code == 401


@pytest.mark.django_db
@pytest.mark.parametrize(
    "filename,content,content_type,max_bytes",
    [
        ("shell.php", b"<?php echo 1;", "video/mp4", None),
        ("xss.svg", b"<svg/>", "image/svg+xml", None),
        ("fake.mp4", b"<html/>", "text/html", None),
        ("empty.mp4", b"", "video/mp4", None),
        ("too_big.mp4", b"0123456789ABCDEFGH", "video/mp4", "16"),
    ],
)
def test_video_upload_file_validation_rejects_unsafe_inputs(
    client, auth_user, monkeypatch, filename, content, content_type, max_bytes
):
    """Rejects disallowed extensions, non-video MIME types, empty files, and oversized uploads."""
    if max_bytes:
        monkeypatch.setenv("TRACKER_MAX_VIDEO_ARCHIVE_BYTES", max_bytes)
    client.force_login(auth_user)
    url = reverse("intelligent_tracker_api:video_gallery_upload")
    resp = client.post(
        url,
        {"file": SimpleUploadedFile(filename, content, content_type=content_type)},
        format="multipart",
    )
    assert resp.status_code == 400


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8000/stream",
        "http://localhost:8000/stream",
        "http://[::1]:8000/stream",
        "http://[::ffff:127.0.0.1]:8000/stream",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://10.0.0.5:8000/stream",
        "http://172.16.0.1:8000/stream",
        "http://192.168.1.50:8000/stream",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://metadata/computeMetadata/v1/",
        "http://user:pass@example.com/stream",
        "file:///etc/passwd",
        "ftp://example.com/clip.mp4",
        "mock://",
    ],
)
def test_ssrf_blocks_unsafe_targets_by_default(bad_url):
    """Shared SSRF guard blocks loopback, RFC1918, IPv4-mapped IPv6, metadata, creds, and non-HTTP."""
    with override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=[]):
        assert is_safe_outbound_url(bad_url) is False


def test_ssrf_dns_rebind_and_allowed_hosts_opt_in():
    """DNS-resolved private IPs are blocked; INTELLIGENT_TRACKER_ALLOWED_HOSTS opts in LAN trackers only."""
    private_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.9", 8000))]
    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=[]),
        patch("intelligent_tracker_hub.api._ssrf.socket.getaddrinfo", return_value=private_addr),
    ):
        assert is_safe_outbound_url("http://rebind.example.com:8000/live/") is False

    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.10.0/24", "edge.lan:8080"]),
        patch("intelligent_tracker_hub.api._ssrf.socket.getaddrinfo", side_effect=socket.gaierror),
    ):
        assert is_safe_outbound_url("http://192.168.10.42:8000/live/") is True
        assert is_safe_outbound_url("http://192.168.11.42:8000/live/") is False
        assert is_safe_outbound_url("http://edge.lan:8080/live/") is True
        assert is_safe_outbound_url("http://edge.lan:9999/live/") is False
        # Metadata endpoints stay blocked unconditionally
        assert is_safe_outbound_url("http://169.254.169.254/latest/meta-data/") is False
        assert is_safe_outbound_url("http://metadata.google.internal/computeMetadata/v1/") is False


def test_video_streaming_and_archival_block_ssrf_and_redirects():
    """_stream_remote_edge and _download_remote_video disable redirects and block 3xx/SSRF targets."""
    mock_req = MagicMock(headers={}, META={})
    with patch("intelligent_tracker_hub.api.video_streaming.requests.get") as mock_get:
        resp = _stream_remote_edge(mock_req, "http://127.0.0.1:8000/secret.mp4", False)
        assert resp.status_code == 403
        content, err = _download_remote_video("http://169.254.169.254/latest/meta-data/")
        assert content is None and err.status_code == 400
        mock_get.assert_not_called()

    mock_redirect = MagicMock(status_code=302, headers={"Location": "http://127.0.0.1/internal.mp4"})
    with patch("intelligent_tracker_hub.api.video_streaming.requests.get", return_value=mock_redirect) as mock_get:
        resp = _stream_remote_edge(mock_req, "https://edge.example.invalid/clip.mp4", False)
        assert resp.status_code == 403
        assert mock_get.call_args.kwargs["allow_redirects"] is False
        mock_redirect.close.assert_called_once()

    mock_redirect_dl = MagicMock(status_code=302, headers={"Location": "http://169.254.169.254/meta"})
    with patch("intelligent_tracker_hub.api.video_streaming.requests.get", return_value=mock_redirect_dl) as mock_get:
        content, err = _download_remote_video("https://edge.example.invalid/clip.mp4")
        assert content is None and err.status_code == 403
        assert mock_get.call_args.kwargs["allow_redirects"] is False
        mock_redirect_dl.close.assert_called_once()
