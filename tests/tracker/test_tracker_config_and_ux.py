"""Tests for global INTELLIGENT_TRACKER_BASE_URL resolution, SSRF safety, and secret alignment."""

from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from django.urls import reverse

from enterprise_website.settings import integrations as integrations_settings
from intelligent_tracker_hub.api._telemetry import (
    _BLOCKED_METADATA_HOSTS,
    build_edge_telemetry_url,
    build_tracker_status_summary,
    get_tracker_base_url,
    resolve_camera_stream_url,
)
from intelligent_tracker_hub.models import Camera, CameraStatus
from intelligent_tracker_hub.plugin import IntelligentTrackerPlugin
from intelligent_tracker_hub.security import get_tracker_secret_key


def test_secret_and_base_url_defaults_aligned():
    """Plugin defaults avoid hardcoded secrets, and security helper fails closed when unset."""
    assert IntelligentTrackerPlugin.settings_defaults["INTELLIGENT_TRACKER_BASE_URL"] == ""
    assert IntelligentTrackerPlugin.settings_defaults["INTELLIGENT_TRACKER_SECRET_KEY"] == ""
    assert integrations_settings.INTELLIGENT_TRACKER_BASE_URL == ""
    assert get_tracker_secret_key() == integrations_settings.INTELLIGENT_TRACKER_SECRET_KEY
    with override_settings(INTELLIGENT_TRACKER_SECRET_KEY=""):
        assert get_tracker_secret_key() == ""
    with override_settings(INTELLIGENT_TRACKER_SECRET_KEY=None):
        assert get_tracker_secret_key() == ""


def test_resolve_camera_stream_url_precedence_and_ssrf_blocking():
    """Per-camera stream_url overrides global base URL; blocked SSRF URLs never fall back."""
    cam_blank = Camera(camera_id="cam-01", stream_url="")
    cam_custom = Camera(camera_id="cam-02", stream_url="http://edge-custom.invalid:9000/live/cam-02/")
    cam_mock = Camera(camera_id="cam-03", stream_url="mock://")
    cam_meta = Camera(camera_id="cam-04", stream_url="http://169.254.169.254/latest/meta-data/")
    gcp_meta_host = next(h for h in _BLOCKED_METADATA_HOSTS if "." in h)
    cam_gcp = Camera(camera_id="cam-05", stream_url=f"http://{gcp_meta_host}./computeMetadata/v1/")

    with override_settings(INTELLIGENT_TRACKER_BASE_URL=""):
        assert get_tracker_base_url() == ""
        assert resolve_camera_stream_url(cam_blank) == ""
        assert resolve_camera_stream_url(None) == ""
        assert resolve_camera_stream_url(cam_custom) == "http://edge-custom.invalid:9000/live/cam-02/"

    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://tracker.example.invalid:8000/"):
        assert get_tracker_base_url() == "http://tracker.example.invalid:8000"
        assert resolve_camera_stream_url(cam_blank) == "http://tracker.example.invalid:8000/live/cam-01/"
        assert (
            build_edge_telemetry_url(cam_blank)
            == "http://tracker.example.invalid:8000/api/cameras/cam-01/telemetry"
        )
        assert resolve_camera_stream_url(cam_custom) == "http://edge-custom.invalid:9000/live/cam-02/"
        assert resolve_camera_stream_url(cam_mock) == "mock://"
        assert resolve_camera_stream_url(cam_meta) == ""
        assert resolve_camera_stream_url(cam_gcp) == ""
        assert build_edge_telemetry_url(cam_meta) == ""

    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://169.254.169.254/"):
        assert get_tracker_base_url() == ""
        assert resolve_camera_stream_url(cam_blank) == ""
        summary = build_tracker_status_summary([cam_blank])
        assert summary["base_url_configured"] is False
        assert summary["base_url_invalid"] is True
        assert summary["mode"] == "simulated"


def test_build_tracker_status_summary_modes():
    """Summary reports simulated, live, and mixed modes based on resolved camera URLs."""
    cam_blank = Camera(camera_id="cam-a", stream_url="")
    cam_mock = Camera(camera_id="cam-b", stream_url="mock://")
    cam_remote = Camera(camera_id="cam-c", stream_url="http://edge.example.invalid:8000/live/cam-c/")

    with override_settings(INTELLIGENT_TRACKER_BASE_URL=""):
        assert build_tracker_status_summary([cam_blank, cam_mock])["mode"] == "simulated"
        assert build_tracker_status_summary([cam_remote])["mode"] == "live"
        mixed = build_tracker_status_summary([cam_remote, cam_mock])
        assert mixed["mode"] == "mixed"
        assert mixed["remote_camera_count"] == 1
        assert mixed["mock_camera_count"] == 1

    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://tracker.example.invalid:8000"):
        live = build_tracker_status_summary([cam_blank])
        assert live["mode"] == "live"
        assert live["base_url_configured"] is True
        assert live["base_url"] == "http://tracker.example.invalid:8000"


@pytest.mark.django_db
def test_stream_proxy_uses_global_base_url_and_mock_param(client, auth_user):
    """LiveStreamProxyApiView resolves global base URL and honors ?mock=1 override."""
    client.force_login(auth_user)
    Camera.objects.create(camera_id="cam-global-01", name="Global Cam", stream_url="", status=CameraStatus.ONLINE)
    url = reverse("intelligent_tracker_api:camera_stream_live", kwargs={"camera_id": "cam-global-01"})

    async def _one_frame(*_args, **_kwargs):
        yield b"--frame\r\n"

    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://tracker.example.invalid:8000"):
        with patch("intelligent_tracker_hub.api.streaming.stream_mjpeg_gateway", side_effect=_one_frame) as mock_gw:
            resp = client.get(f"{url}?single_frame=1")
            assert resp.status_code == 200
            assert resp["X-Stream-Source"] == "edge-proxy"
            assert mock_gw.call_args.kwargs["stream_url"] == "http://tracker.example.invalid:8000/live/cam-global-01/"

        with patch("intelligent_tracker_hub.api.streaming.stream_mjpeg_gateway", side_effect=_one_frame) as mock_gw:
            resp_mock = client.get(f"{url}?mock=1&single_frame=1")
            assert resp_mock.status_code == 200
            assert resp_mock["X-Stream-Source"] == "synthetic-mock"
            assert mock_gw.call_args.kwargs["stream_url"] == ""


def _mock_telemetry_resp(status_code: int, payload: dict | None = None) -> MagicMock:
    resp = MagicMock(status_code=status_code)
    if payload is not None:
        resp.json.return_value = payload
    return resp


@pytest.mark.django_db
def test_live_telemetry_fallback_reason_reporting(client, auth_user):
    """Telemetry reports distinct fallback reasons for unconfigured, blocked, mock, and unreachable edges."""
    client.force_login(auth_user)
    cam_blank = Camera.objects.create(camera_id="cam-fb-blank", name="Blank", stream_url="")
    cam_blocked = Camera.objects.create(
        camera_id="cam-fb-blocked", name="Blocked", stream_url="http://169.254.169.254/latest/"
    )
    url_blank = reverse("intelligent_tracker_api:camera_telemetry_live", kwargs={"camera_id": cam_blank.camera_id})
    url_blocked = reverse("intelligent_tracker_api:camera_telemetry_live", kwargs={"camera_id": cam_blocked.camera_id})

    with override_settings(INTELLIGENT_TRACKER_BASE_URL=""):
        r_unconf = client.get(url_blank)
        assert r_unconf.json()["fallback_reason"] == "unconfigured" and r_unconf.json()["edge_reachable"] is False
        assert r_unconf["X-Stream-Source"] == "synthetic-mock" and r_unconf["X-Stream-Fallback"] == "unconfigured"

    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://tracker.example.invalid:8000"):
        r_blocked = client.get(url_blocked)
        assert r_blocked.json()["fallback_reason"] == "blocked-url" and r_blocked["X-Stream-Fallback"] == "blocked-url"
        r_mock = client.get(f"{url_blank}?mock=1")
        assert r_mock.json()["fallback_reason"] == "mock-param" and r_mock["X-Stream-Fallback"] == "mock-param"

        with patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=_mock_telemetry_resp(503)) as mock_get:
            r_down = client.get(url_blank)
        mock_get.assert_called_once_with(
            "http://tracker.example.invalid:8000/api/cameras/cam-fb-blank/telemetry", timeout=1.5, allow_redirects=False
        )
        assert r_down.json()["fallback_reason"] == "edge-unreachable" and r_down.json()["edge_reachable"] is False
        assert r_down["X-Stream-Fallback"] == "edge-unreachable"

        mock_ok = _mock_telemetry_resp(200, {"fps": 30, "active_tracks": []})
        with patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=mock_ok):
            r_live = client.get(url_blank)
        assert r_live.json()["source"] == "edge-proxy" and r_live.json()["edge_reachable"] is True
        assert r_live["X-Stream-Source"] == "edge-proxy" and "X-Stream-Fallback" not in r_live


@pytest.mark.django_db
def test_dashboard_and_camera_upsert_respect_base_url(client, auth_user):
    """Auto-provisioned and blank cameras inherit INTELLIGENT_TRACKER_BASE_URL instead of silent mock://."""
    client.force_login(auth_user)
    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://tracker.example.invalid:8000"):
        resp = client.get(reverse("intelligent_tracker_hub:dashboard"))
        assert resp.status_code == 200
        assert resp.context["tracker_configured"] is True
        assert resp.context["tracker_base_url"] == "http://tracker.example.invalid:8000"
        assert resp.context["tracker_status"]["mode"] == "live"
        auto_cam = Camera.objects.get(camera_id="cam-north-gate-01")
        assert auto_cam.stream_url == ""
        assert auto_cam.status == CameraStatus.OFFLINE
        assert auto_cam.last_heartbeat is None

        client.post(
            reverse("intelligent_tracker_hub:camera_upsert"),
            {"camera_id": "cam-inherited-01", "name": "Inherited Gate", "stream_url": ""},
        )
        inherited = Camera.objects.get(camera_id="cam-inherited-01")
        assert inherited.stream_url == ""

        client.post(
            reverse("intelligent_tracker_hub:camera_upsert"),
            {"camera_id": "cam-override-mock", "name": "Demo Gate", "stream_url": "mock://"},
        )
        assert Camera.objects.get(camera_id="cam-override-mock").stream_url == "mock://"


@pytest.mark.django_db
def test_dashboard_status_banner_and_no_mock_onerror_lockin(client, auth_user):
    """Dashboard renders dynamic SIM/LIVE/DEGRADED banner, retry controls, and no ?mock=1 onerror lock-in."""
    client.force_login(auth_user)
    url = reverse("intelligent_tracker_hub:dashboard")
    Camera.objects.create(camera_id="cam-ux-01", name="UX Gate", stream_url="", status=CameraStatus.OFFLINE)

    with override_settings(INTELLIGENT_TRACKER_BASE_URL=""):
        html_sim = client.get(url).content.decode("utf-8")
        assert 'id="trackerStatusBadge"' in html_sim
        assert 'data-mode="simulated"' in html_sim
        assert 'id="trackerStatusBanner"' in html_sim
        assert 'id="btnRetryTrackerFeeds"' in html_sim
        assert 'id="btn-retry-cam-ux-01"' in html_sim
        assert "handleStreamError(this, 'cam-ux-01')" in html_sim
        assert "data-live-src=" in html_sim
        assert "?mock=1" not in html_sim

    with override_settings(INTELLIGENT_TRACKER_BASE_URL="http://tracker.example.invalid:8000"):
        html_live = client.get(url).content.decode("utf-8")
        assert 'data-mode="live"' in html_live
        assert "http://tracker.example.invalid:8000" in html_live

        Camera.objects.create(camera_id="cam-ux-mock", name="Mock Gate", stream_url="mock://")
        html_mixed = client.get(url).content.decode("utf-8")
        assert 'data-mode="mixed"' in html_mixed
