"""Dev-only middleware that injects the Wire Contract v1 observation HUD into HTML responses.

Strict no-op unless ``settings.DEBUG`` is True, ``FRONTIER_DEBUG_OBSERVATIONS=1``,
``REMOTE_ADDR`` is loopback, and the observation engine is importable.
"""

import json
import os
import re

from enterprise_website import diagnostic_bridge as bridge

_BODY_CLOSE_RE = re.compile(rb"</body>", re.IGNORECASE)
_RECORDING_ID_RE = re.compile(r"[^A-Za-z0-9._-]")
_MAX_RECORDING_ID_LEN = 128
_TOKEN_REQUIRE_ENV = "FRONTIER_OBS_REQUIRE_TOKEN"
_HUD_MARKER = b"/api/diagnostics/hud.js"
_HUD_SCRIPT = f'<script src="{bridge.DIAGNOSTICS_BASE_PATH}/hud.js" defer></script>'
_RECORDING_HEADER = "X-Debug-Recording-Id"


def _is_debug_enabled() -> bool:
    try:
        from django.conf import settings

        return bool(getattr(settings, "DEBUG", False))
    except Exception:
        return False


def _sanitize_recording_id(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = _RECORDING_ID_RE.sub("", str(raw).strip())
    return cleaned[:_MAX_RECORDING_ID_LEN]


def _get_recording_id(request) -> str:
    headers = getattr(request, "headers", None) or {}
    meta = getattr(request, "META", None) or {}
    raw = headers.get(_RECORDING_HEADER) or meta.get("HTTP_X_DEBUG_RECORDING_ID")
    return _sanitize_recording_id(raw)


def _read_optional_obs_token() -> str:
    if os.environ.get(_TOKEN_REQUIRE_ENV) != "1":
        return ""
    try:
        import observation_token

        token_path = bridge._REPO_ROOT / ".diagnostics" / observation_token.TOKEN_NAME
        if not token_path.is_file():
            return ""
        return token_path.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _build_hud_snippet() -> bytes:
    """Build the bootstrap gate + optional token + deferred HUD script tag."""
    inline_parts = ["window.__FRONTIER_DEBUG__ = true;"]
    token = _read_optional_obs_token()
    if token:
        encoded = json.dumps(token).replace("<", "\\u003c")
        inline_parts.append(f"window.__FRONTIER_OBS_TOKEN__ = {encoded};")
    snippet = f"<script>{' '.join(inline_parts)}</script>{_HUD_SCRIPT}\n"
    return snippet.encode("utf-8")


def _is_injectable_response(response) -> bool:
    if getattr(response, "streaming", False):
        return False
    content_type = str(response.get("Content-Type", "") or "").lower()
    if not content_type.startswith("text/html"):
        return False
    disposition = str(response.get("Content-Disposition", "") or "").lower()
    if disposition.startswith("attachment"):
        return False
    content = getattr(response, "content", b"") or b""
    return bool(content) and _HUD_MARKER not in content


def _inject_before_body_close(response, snippet: bytes) -> None:
    content = response.content
    matches = list(_BODY_CLOSE_RE.finditer(content))
    if not matches:
        return
    insert_at = matches[-1].start()
    updated = content[:insert_at] + snippet + content[insert_at:]
    response.content = updated
    if "Content-Length" in response:
        response["Content-Length"] = str(len(updated))


class DiagnosticHudMiddleware:
    """Inject ``hud.js`` into loopback dev HTML responses without template changes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def _is_active(self, request) -> bool:
        if not _is_debug_enabled():
            return False
        if not bridge.observations_enabled():
            return False
        if not bridge.is_diagnostics_engine_available():
            return False
        host = (getattr(request, "META", None) or {}).get("REMOTE_ADDR", "")
        return bridge.is_loopback_client(host)

    def __call__(self, request):
        if not self._is_active(request):
            return self.get_response(request)

        recording_id = _get_recording_id(request)
        if recording_id:
            request.debug_recording_id = recording_id

        response = self.get_response(request)
        if recording_id:
            response[_RECORDING_HEADER] = recording_id
        if _is_injectable_response(response):
            _inject_before_body_close(response, _build_hud_snippet())
        return response


def _is_diagnostics_response(response) -> bool:
    return str(response.get(bridge.CONTRACT_HEADER, "") or "") == bridge.CONTRACT_VERSION


class DiagnosticsSafeRedirectMiddleware:
    """Skip Wagtail redirect DB lookups for Wire Contract v1 diagnostics responses."""

    def __init__(self, get_response):
        from wagtail.contrib.redirects.middleware import RedirectMiddleware

        self._redirect_mw = RedirectMiddleware(get_response)
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code != 404 or _is_diagnostics_response(response):
            return response
        return self._redirect_mw.process_response(request, response)
