"""Unit and Wire Contract v1 tests for the Django observation connector."""

import base64
import json
import logging
from pathlib import Path

import pytest
from django.test import Client

from enterprise_website import diagnostic_bridge as bridge

pytestmark = pytest.mark.django_db

OBS_URL = "/api/diagnostics/observation"
OBS_LIST_URL = "/api/diagnostics/observations"
HEALTH_URL = "/api/diagnostics/health"
HUD_URL = "/api/diagnostics/hud.js"
VALID_RECORD = {
    "kind": "note",
    "page_path": "/",
    "selector": "body",
    "message": "Connector contract smoke note",
}
PNG_HEADER = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(autouse=True)
def isolate_bridge(monkeypatch, tmp_path):
    """Isolate engine cache, env flags, and `.diagnostics/` workspace per test."""
    bridge.reset_engine_cache(reset_warning=True)
    monkeypatch.setattr(bridge, "_REPO_ROOT", tmp_path)
    monkeypatch.delenv("SYSTEM_DIAGNOSTICS_DIR", raising=False)
    monkeypatch.delenv("FRONTIER_DEBUG_OBSERVATIONS", raising=False)
    monkeypatch.delenv("FRONTIER_OBS_REQUIRE_TOKEN", raising=False)
    yield tmp_path
    bridge.reset_engine_cache(reset_warning=True)


@pytest.fixture
def client():
    return Client(enforce_csrf_checks=True)


def _post_json(client, url, payload, **extra):
    return client.post(
        url,
        data=json.dumps(payload),
        content_type="application/json",
        **extra,
    )


def test_disabled_by_default_and_zero_flag(client, monkeypatch):
    resp = client.get(HEALTH_URL)
    assert resp.status_code == 404
    assert resp["X-Diagnostics-Contract"] == "1"
    assert resp.json()["error"] == "not_found"

    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "0")
    resp_zero = client.get(HEALTH_URL)
    assert resp_zero.status_code == 404
    assert resp_zero["X-Diagnostics-Contract"] == "1"
    assert resp_zero.json()["error"] == "not_found"


def test_vendored_fallback_when_external_skills_absent(client, monkeypatch, tmp_path):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "empty_home")
    candidates = bridge._engine_candidates()
    assert candidates[-1] == bridge._VENDORED_SCRIPTS
    assert bridge._resolve_engine_dir() == bridge._VENDORED_SCRIPTS

    resp = client.get(HEALTH_URL)
    assert resp.status_code == 200
    assert resp["X-Diagnostics-Contract"] == "1"
    assert resp.json()["contract_version"] == 1


def test_external_skill_precedes_vendored_fallback(monkeypatch, tmp_path):
    ext_scripts = tmp_path / ".claude" / "skills" / "system-diagnostics" / "scripts"
    ext_scripts.mkdir(parents=True)
    (ext_scripts / "observation_routes.py").write_text(
        "LOOPBACK_HOSTS = ('127.0.0.1',)\n"
        "def handle(method, rel_path, query, headers, client_host, body=b'', workspace=None, env=None):\n"
        "    return 200, {'Content-Type': 'application/json', 'X-Diagnostics-Contract': '1'}, b'{\"source\":\"external\"}'\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")

    assert bridge._resolve_engine_dir() == ext_scripts
    status, headers, payload = bridge.handle_diagnostics_request(
        "GET", "/health", "", {}, "127.0.0.1", b"", tmp_path
    )
    assert status == 200
    assert headers["X-Diagnostics-Contract"] == "1"
    assert json.loads(payload)["source"] == "external"


def test_system_diagnostics_dir_override_precedence(monkeypatch, tmp_path):
    fake_dir = tmp_path / "custom_engine"
    fake_dir.mkdir()
    (fake_dir / "observation_routes.py").write_text(
        "LOOPBACK_HOSTS = ('127.0.0.1',)\n"
        "def handle(method, rel_path, query, headers, client_host, body=b'', workspace=None, env=None):\n"
        "    return 200, {'Content-Type': 'application/json', 'X-Diagnostics-Contract': '1'}, b'{\"source\":\"override\"}'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SYSTEM_DIAGNOSTICS_DIR", str(fake_dir))
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")

    status, headers, payload = bridge.handle_diagnostics_request(
        "GET", "/health", "", {}, "127.0.0.1", b"", tmp_path
    )
    assert status == 200
    assert headers["X-Diagnostics-Contract"] == "1"
    assert json.loads(payload)["source"] == "override"


def test_missing_engine_warns_once_and_returns_404_json(client, monkeypatch, caplog):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    monkeypatch.setattr(bridge, "_engine_candidates", lambda: [])
    bridge.reset_engine_cache(reset_warning=True)

    with caplog.at_level(logging.WARNING, logger=bridge.__name__):
        first = client.get(HEALTH_URL)
        second = client.get(HEALTH_URL)

    assert first.status_code == 404
    assert second.status_code == 404
    assert first["X-Diagnostics-Contract"] == "1"
    assert first.json()["error"] == "not_found"
    assert len([r for r in caplog.records if "no observation engine" in r.message]) == 1


def test_non_loopback_returns_403_without_reading_body(monkeypatch, tmp_path):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")

    class SpyRequest:
        method = "POST"
        META = {"REMOTE_ADDR": "203.0.113.10", "QUERY_STRING": ""}
        headers = {"Content-Type": "application/json"}

        def read(self, _limit=-1):
            raise AssertionError("request body must not be read for non-loopback clients")

    resp = bridge.django_diagnostics_view(SpyRequest(), rest="observation", workspace_root=tmp_path)
    assert resp.status_code == 403
    assert resp["X-Diagnostics-Contract"] == "1"
    assert json.loads(resp.content)["error"] == "forbidden"


def test_optional_token_gating_and_open_paths(client, monkeypatch, isolate_bridge):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    monkeypatch.setenv("FRONTIER_OBS_REQUIRE_TOKEN", "1")

    assert client.get(HEALTH_URL).status_code == 200
    assert client.get(HUD_URL).status_code == 200

    denied = client.get(OBS_LIST_URL)
    assert denied.status_code == 401
    assert denied["X-Diagnostics-Contract"] == "1"
    assert denied.json()["error"] == "unauthorized"

    token = (isolate_bridge / ".diagnostics" / "observation_token").read_text(encoding="utf-8").strip()
    allowed = client.get(OBS_LIST_URL, HTTP_X_FRONTIER_OBS_TOKEN=token)
    assert allowed.status_code == 200
    assert allowed["X-Diagnostics-Contract"] == "1"


def test_dry_run_csrf_exempt_and_no_append_slash_redirect(client, monkeypatch):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    resp = _post_json(client, f"{OBS_URL}?dry_run=1", VALID_RECORD)
    assert resp.status_code == 200
    assert resp["X-Diagnostics-Contract"] == "1"
    data = resp.json()
    assert data["dry_run"] is True
    assert data["fingerprint"].startswith("OBS-")


def test_invalid_json_invalid_record_oversize_and_wrong_mime(client, monkeypatch):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")

    bad_json = client.post(OBS_URL, data="{not json", content_type="application/json")
    assert bad_json.status_code == 400
    assert bad_json.json()["error"] == "invalid_json"

    bad_rec = _post_json(client, OBS_URL, {"kind": "bogus", "message": "nope"})
    assert bad_rec.status_code == 400
    assert bad_rec.json()["error"] == "invalid_record"

    oversize = client.post(OBS_URL, data="a" * 70000, content_type="application/json")
    assert oversize.status_code == 413
    assert oversize.json()["error"] == "payload_too_large"

    wrong_mime = client.post(OBS_URL, data="hello", content_type="text/plain")
    assert wrong_mime.status_code == 415
    assert wrong_mime.json()["error"] == "unsupported_media_type"


def test_list_unknown_id_and_hud_bundle(client, monkeypatch):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")

    listing = client.get(OBS_LIST_URL)
    assert listing.status_code == 200
    assert listing["X-Diagnostics-Contract"] == "1"
    assert listing.json()["observations"] == []

    missing = client.get(f"{OBS_LIST_URL}/OBS-99999")
    assert missing.status_code == 404
    assert missing["X-Diagnostics-Contract"] == "1"
    assert missing.json()["error"] == "not_found"

    hud = client.get(HUD_URL)
    assert hud.status_code == 200
    assert hud["X-Diagnostics-Contract"] == "1"
    assert hud["Cache-Control"] == "no-store"
    assert b"__FRONTIER_DEBUG__" in hud.content


def test_screenshot_upload_exceeds_64kb(client, monkeypatch):
    monkeypatch.setenv("FRONTIER_DEBUG_OBSERVATIONS", "1")
    created = _post_json(client, OBS_URL, VALID_RECORD)
    assert created.status_code == 201
    obs_id = created.json()["id"]

    # Create a PNG payload > 64 KB raw (~120 KB base64) to prove 8 MiB screenshot cap applies.
    png_bytes = PNG_HEADER + (b"\x00" * (90 * 1024))
    encoded = base64.b64encode(png_bytes).decode("ascii")
    assert len(encoded) > bridge.MAX_BODY_READ

    shot_url = f"{OBS_LIST_URL}/{obs_id}/screenshot"
    resp = _post_json(client, shot_url, {"png": encoded, "tier": 2})
    assert resp.status_code == 201
    assert resp["X-Diagnostics-Contract"] == "1"
