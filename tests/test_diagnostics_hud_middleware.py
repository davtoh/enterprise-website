"""Unit tests for DiagnosticHudMiddleware and optional GET /api/diagnostics/perf."""

import pytest
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import Client, RequestFactory

from enterprise_website import diagnostic_bridge as bridge
from enterprise_website.diagnostic_hud import DiagnosticHudMiddleware

PERF_URL = "/api/diagnostics/perf"
SAMPLE_HTML = "<!doctype html><html><head></head><body><h1>Hello</h1></body></html>"


@pytest.fixture(autouse=True)
def isolate_hud(monkeypatch, tmp_path):
    """Isolate engine cache, env flags, and `.diagnostics/` workspace per test."""
    bridge.reset_engine_cache(reset_warning=True)
    monkeypatch.setattr(bridge, "_REPO_ROOT", tmp_path)
    monkeypatch.delenv("SYSTEM_DIAGNOSTICS_DIR", raising=False)
    monkeypatch.delenv("FRONTIER_DEBUG_OBSERVATIONS", raising=False)
    monkeypatch.delenv("FRONTIER_OBS_REQUIRE_TOKEN", raising=False)
    yield tmp_path
    bridge.reset_engine_cache(reset_warning=True)


@pytest.fixture
def rf():
    return RequestFactory()


def _make_middleware(response):
    return DiagnosticHudMiddleware(lambda _req: response)


def _html_response(html=SAMPLE_HTML, content_type="text/html; charset=utf-8", set_length=False):
    resp = HttpResponse(html, content_type=content_type)
    if set_length:
        resp["Content-Length"] = str(len(resp.content))
    return resp


def test_injects_bootstrap_and_hud_script_on_loopback_dev_html(rf, settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    req = rf.get("/", REMOTE_ADDR="127.0.0.1")
    resp = _make_middleware(_html_response(SAMPLE_HTML.replace("</body>", "</BODY>"), set_length=True))(req)

    body = resp.content.decode("utf-8")
    gate_idx = body.index("window.__FRONTIER_DEBUG__ = true;")
    script_idx = body.index('<script src="/api/diagnostics/hud.js" defer></script>')
    close_idx = body.lower().index("</body>")
    assert gate_idx < script_idx < close_idx
    assert "window.__FRONTIER_OBS_TOKEN__" not in body
    assert int(resp["Content-Length"]) == len(resp.content)


def test_no_double_injection_when_hud_marker_present(rf, settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    already = SAMPLE_HTML.replace("</body>", '<script src="/api/diagnostics/hud.js" defer></script></body>')
    req = rf.get("/", REMOTE_ADDR="127.0.0.1")
    resp = _make_middleware(_html_response(already))(req)
    assert resp.content.decode("utf-8").count("/api/diagnostics/hud.js") == 1


@pytest.mark.parametrize(
    "debug,enabled,remote_addr",
    [
        (False, "1", "127.0.0.1"),
        (True, None, "127.0.0.1"),
        (True, "0", "127.0.0.1"),
        (True, "1", "203.0.113.10"),
    ],
)
def test_skips_injection_when_gated_off_or_remote(rf, settings, monkeypatch, debug, enabled, remote_addr):
    settings.DEBUG = debug
    if enabled is not None:
        monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", enabled)
    req = rf.get("/", REMOTE_ADDR=remote_addr)
    resp = _make_middleware(_html_response())(req)
    assert b"/api/diagnostics/hud.js" not in resp.content


def test_skips_json_streaming_attachment_and_missing_engine(rf, settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    req = rf.get("/", REMOTE_ADDR="127.0.0.1")

    json_resp = _make_middleware(JsonResponse({"ok": True}))(req)
    assert b"hud.js" not in json_resp.content

    mjpeg_resp = _make_middleware(
        StreamingHttpResponse(iter([b"--frame\r\n"]), content_type="multipart/x-mixed-replace; boundary=frame")
    )(req)
    assert mjpeg_resp.streaming is True

    attachment = _html_response()
    attachment["Content-Disposition"] = 'attachment; filename="page.html"'
    att_resp = _make_middleware(attachment)(req)
    assert b"hud.js" not in att_resp.content

    monkeypatch.setattr(bridge, "is_diagnostics_engine_available", lambda: False)
    missing_resp = _make_middleware(_html_response())(req)
    assert b"hud.js" not in missing_resp.content


def test_token_snippet_only_emitted_when_required_and_present(rf, settings, monkeypatch, isolate_hud):
    settings.DEBUG = True
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    monkeypatch.setenv("FRONTIER_OBS_REQUIRE_TOKEN", "1")
    req = rf.get("/", REMOTE_ADDR="127.0.0.1")

    no_file = _make_middleware(_html_response())(req)
    assert b"__FRONTIER_OBS_TOKEN__" not in no_file.content

    diag_dir = isolate_hud / ".diagnostics"
    diag_dir.mkdir(parents=True, exist_ok=True)
    (diag_dir / "observation_token").write_text("tok-secret-123\n", encoding="utf-8")

    with_file = _make_middleware(_html_response())(req)
    body = with_file.content.decode("utf-8")
    assert 'window.__FRONTIER_OBS_TOKEN__ = "tok-secret-123";' in body


def test_recording_id_passthrough_and_sanitization(rf, settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    req = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_DEBUG_RECORDING_ID="rec-42_ok\r\nInjected: bad")
    resp = _make_middleware(_html_response())(req)
    assert req.debug_recording_id == "rec-42_okInjectedbad"
    assert resp["X-Debug-Recording-Id"] == "rec-42_okInjectedbad"


@pytest.mark.django_db
def test_perf_endpoint_gating_and_payload_shape(settings, monkeypatch, isolate_hud):
    client = Client()
    settings.DEBUG = True
    settings.CELERY_BROKER_URL = "redis://secret-broker:6379/0"

    disabled = client.get(PERF_URL)
    assert disabled.status_code == 404
    assert disabled["X-Diagnostics-Contract"] == "1"

    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    remote_status, remote_headers, _ = bridge.handle_diagnostics_request(
        "GET", "/perf", "", {}, "203.0.113.10", b"", isolate_hud
    )
    assert remote_status == 403
    assert remote_headers["X-Diagnostics-Contract"] == "1"

    ok = client.get(PERF_URL)
    assert ok.status_code == 200
    assert ok["X-Diagnostics-Contract"] == "1"
    assert ok["Cache-Control"] == "no-store"
    data = ok.json()
    assert {"ts", "uptime_s", "db", "celery"} <= set(data.keys())
    assert data["celery"]["configured"] is True
    assert "secret-broker" not in ok.content.decode("utf-8")

    monkeypatch.setenv("FRONTIER_OBS_REQUIRE_TOKEN", "1")
    assert client.get(PERF_URL).status_code == 401
    token = (isolate_hud / ".diagnostics" / "observation_token").read_text(encoding="utf-8").strip()
    authed = client.get(PERF_URL, HTTP_X_FRONTIER_OBS_TOKEN=token)
    assert authed.status_code == 200


def test_redirect_middleware_skips_diagnostics_404_responses(rf, monkeypatch):
    from enterprise_website.diagnostic_hud import DiagnosticsSafeRedirectMiddleware

    calls = []

    class FakeRedirectMiddleware:
        def __init__(self, get_response):
            self.get_response = get_response

        def process_response(self, request, response):
            calls.append(request.path)
            return response

    monkeypatch.setattr(
        "wagtail.contrib.redirects.middleware.RedirectMiddleware",
        FakeRedirectMiddleware,
    )

    diag_404 = HttpResponse("not found", status=404)
    diag_404[bridge.CONTRACT_HEADER] = bridge.CONTRACT_VERSION
    mw = DiagnosticsSafeRedirectMiddleware(lambda _req: diag_404)
    assert mw(rf.get("/api/diagnostics/observations/OBS-MISSING")).status_code == 404
    assert calls == []

    normal_404 = HttpResponse("not found", status=404)
    mw_normal = DiagnosticsSafeRedirectMiddleware(lambda _req: normal_404)
    assert mw_normal(rf.get("/missing-page/")).status_code == 404
    assert calls == ["/missing-page/"]

    ok_resp = HttpResponse("ok", status=200)
    mw_ok = DiagnosticsSafeRedirectMiddleware(lambda _req: ok_resp)
    assert mw_ok(rf.get("/ok-page/")).status_code == 200
    assert calls == ["/missing-page/"]
