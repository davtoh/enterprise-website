#!/usr/bin/env python3
"""Hybrid Django observation connector for Wire Contract v1 (`/api/diagnostics/*`).

Resolution order: ``SYSTEM_DIAGNOSTICS_DIR`` -> external skill search paths
(repo ancestors, ``~/.claude/skills/``, sibling folder, ``~/.gemini/config/skills/``)
-> repo-vendored ``enterprise_website/_diagnostics_vendor/scripts`` fallback.
"""

import importlib
import json
import logging
import os
from pathlib import Path
import sys

try:
    from django.views.decorators.csrf import csrf_exempt
except ImportError:  # Django optional for standalone stdlib tests
    def csrf_exempt(view_func):
        view_func.csrf_exempt = True
        return view_func

logger = logging.getLogger(__name__)

_SKILL = "system-diagnostics"
_ENGINE_SENTINEL = "observation_routes.py"
_VENDORED_SCRIPTS = Path(__file__).resolve().parent / "_diagnostics_vendor" / "scripts"
_REPO_ROOT = Path(__file__).resolve().parent.parent
_ENGINE_PREFIXES = ("observation_", "defect_")
_ENGINE_EXACT = ("scaffold_templates",)

DIAGNOSTICS_BASE_PATH = "/api/diagnostics"
ENABLE_ENV = "FRONTIER_DEBUG_OBSERVATIONS"
CONTRACT_HEADER = "X-Diagnostics-Contract"
CONTRACT_VERSION = "1"
MAX_BODY_READ = 65537  # 64 KB + 1 so oversize JSON bodies return 413
MAX_SCREENSHOT_BODY_READ = 8 * 1024 * 1024 + 1  # 8 MiB + 1 for PNG base64 uploads
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")

_obs = None
_loaded_engine_dir: Path | None = None
_missing_engine_warned = False


def _normalize_candidate(path: Path) -> Path:
    return path / "scripts" if (path / "scripts").is_dir() else path


def _engine_candidates() -> list[Path]:
    """Return candidate engine directories in Hybrid priority order."""
    here = Path(__file__).resolve()
    roots = list(here.parents)[:4]
    home = Path.home()
    found: list[Path] = []
    override = os.environ.get("SYSTEM_DIAGNOSTICS_DIR", "").strip()
    if override:
        found.append(Path(override))
    found += [r / ".claude" / "skills" / _SKILL for r in roots]
    found.append(home / ".claude" / "skills" / _SKILL)
    found += [r.parent / _SKILL for r in roots]
    found += [r / "skills" / _SKILL for r in roots]
    found.append(home / ".gemini" / "config" / "skills" / _SKILL)
    found.append(_VENDORED_SCRIPTS)
    return [_normalize_candidate(c) for c in found]


def _resolve_engine_dir(sentinel: str = _ENGINE_SENTINEL) -> Path | None:
    for candidate in _engine_candidates():
        if (candidate / sentinel).is_file():
            return candidate
    return None


def _clear_engine_modules() -> None:
    for name in list(sys.modules):
        if name.startswith(_ENGINE_PREFIXES) or name in _ENGINE_EXACT:
            sys.modules.pop(name, None)


def _load_observation_engine():
    """Load or reload ``observation_routes`` when the active engine dir changes."""
    global _obs, _loaded_engine_dir
    resolved = _resolve_engine_dir(_ENGINE_SENTINEL)
    if resolved is None:
        _obs, _loaded_engine_dir = None, None
        return None
    if _obs is not None and _loaded_engine_dir == resolved:
        return _obs
    existing = sys.modules.get("observation_routes")
    existing_file = getattr(existing, "__file__", None)
    if (
        (_loaded_engine_dir is not None and _loaded_engine_dir != resolved)
        or (existing is not None and (not existing_file or Path(existing_file).resolve().parent != resolved.resolve()))
    ):
        _clear_engine_modules()
    resolved_str = str(resolved)
    if resolved_str in sys.path:
        sys.path.remove(resolved_str)
    sys.path.insert(0, resolved_str)
    try:
        _obs = importlib.import_module("observation_routes")
        _loaded_engine_dir = resolved
    except ImportError:
        _obs, _loaded_engine_dir = None, None
    return _obs


def reset_engine_cache(reset_warning: bool = False) -> None:
    """Reset cached engine state (used by tests switching engine resolution)."""
    global _obs, _loaded_engine_dir, _missing_engine_warned
    _obs, _loaded_engine_dir = None, None
    _clear_engine_modules()
    if reset_warning:
        _missing_engine_warned = False


def _warn_missing_engine_once() -> None:
    global _missing_engine_warned
    if not _missing_engine_warned:
        _missing_engine_warned = True
        logger.warning(
            "FRONTIER_DEBUG_OBSERVATIONS=1 is set, but no observation engine was found. "
            "Restore %s or set SYSTEM_DIAGNOSTICS_DIR to your system-diagnostics/scripts directory.",
            _VENDORED_SCRIPTS,
        )


def is_diagnostics_engine_available() -> bool:
    """Return True when the observation engine can be resolved and imported."""
    return _load_observation_engine() is not None


def observations_enabled() -> bool:
    """Return True only when FRONTIER_DEBUG_OBSERVATIONS=1 and the engine is available."""
    if os.environ.get(ENABLE_ENV) != "1":
        return False
    return _load_observation_engine() is not None


def _max_body_read(method: str, rel_path: str) -> int:
    """Allow 8 MiB (+1) for screenshot uploads; keep other routes at 64 KB (+1)."""
    path = "/" + str(rel_path or "").strip("/")
    if str(method or "").upper() == "POST" and path.startswith("/observations/"):
        rest = path[len("/observations/"):]
        if rest.endswith("/screenshot"):
            obs_id = rest[:-len("/screenshot")]
            if obs_id and "/" not in obs_id:
                return MAX_SCREENSHOT_BODY_READ
    return MAX_BODY_READ


def is_loopback_client(host: str) -> bool:
    """Return True when ``host`` is a permitted loopback address."""
    obs = _load_observation_engine()
    hosts = getattr(obs, "LOOPBACK_HOSTS", LOOPBACK_HOSTS)
    return host in hosts


def _readable(host: str) -> bool:
    return is_loopback_client(host)


def _json_error(code: str, message: str, status: int = 404) -> tuple[int, dict[str, str], bytes]:
    headers = {"Content-Type": "application/json", CONTRACT_HEADER: CONTRACT_VERSION}
    body = json.dumps({"error": code, "message": message}).encode("utf-8")
    return status, headers, body


def _dispatch_perf(obs, headers, client_host: str, ws: Path) -> tuple[int, dict[str, str], bytes]:
    hosts = getattr(obs, "LOOPBACK_HOSTS", LOOPBACK_HOSTS)
    if client_host not in hosts:
        return _json_error("forbidden", "loopback clients only", status=403)
    hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    try:
        import observation_token

        if not observation_token.authorized(ws, hdrs):
            return _json_error("unauthorized", observation_token.DENIED, status=401)
    except ImportError:
        if os.environ.get("FRONTIER_OBS_REQUIRE_TOKEN") == "1":
            return _json_error("unauthorized", "observation token verifier unavailable", status=401)
    from enterprise_website import diagnostic_perf

    return diagnostic_perf.handle_perf_request()


def handle_diagnostics_request(method, rel_path, query, headers, client_host, body=b"", workspace_root=None):
    """Framework-neutral entry point returning ``(status, headers, body_bytes)``."""
    if os.environ.get(ENABLE_ENV) != "1":
        return _json_error("not_found", "diagnostics routes are disabled")
    obs = _load_observation_engine()
    if obs is None:
        _warn_missing_engine_once()
        return _json_error("not_found", "diagnostics engine unavailable")
    ws = Path(workspace_root) if workspace_root is not None else _REPO_ROOT
    norm_path = "/" + str(rel_path or "").strip("/")
    if str(method or "").upper() == "GET" and norm_path == "/perf":
        return _dispatch_perf(obs, headers, client_host, ws)
    return obs.handle(method, rel_path, query, headers, client_host, body, ws)


def _read_django_body(request, limit: int) -> bytes:
    """Read at most ``limit`` bytes from a Django request without buffering oversize bodies."""
    reader = getattr(request, "read", None)
    if callable(reader):
        return reader(limit)
    stream = getattr(request, "stream", None)
    if stream is not None and hasattr(stream, "read"):
        return stream.read(limit)
    return bytes(getattr(request, "body", b"") or b"")[:limit]


@csrf_exempt
def django_diagnostics_view(request, rest: str = "", workspace_root=None):
    """Django view for ``/api/diagnostics/<rest>`` with loopback and env gating."""
    from django.http import HttpResponse

    meta = getattr(request, "META", None) or {}
    host = meta.get("REMOTE_ADDR", "")
    rel = "/" + str(rest or "").lstrip("/")
    method = getattr(request, "method", "GET")
    should_read = observations_enabled() and _readable(host)
    body = _read_django_body(request, _max_body_read(method, rel)) if should_read else b""
    status, resp_headers, payload = handle_diagnostics_request(
        method, rel, meta.get("QUERY_STRING", ""), dict(getattr(request, "headers", None) or {}),
        host, body, workspace_root,
    )
    response = HttpResponse(payload, status=status)
    for key, value in (resp_headers or {}).items():
        response[key] = value
    return response


def get_diagnostics_urlpatterns(workspace_root=None):
    """Return URL patterns for ``/api/diagnostics/<rest>`` without trailing slashes."""
    from django.urls import re_path

    base = DIAGNOSTICS_BASE_PATH.strip("/")

    @csrf_exempt
    def _view(request, rest: str = ""):
        return django_diagnostics_view(request, rest=rest, workspace_root=workspace_root)

    return [re_path(rf"^{base}/(?P<rest>.*)$", _view, name="frontier_diagnostics")]


def register_observation_routes(app=None, workspace_root=None) -> bool:
    """Return True when enabled; mount ``get_diagnostics_urlpatterns()`` in ``urls.py``."""
    return observations_enabled()
