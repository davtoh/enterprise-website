#!/usr/bin/env python3
"""Opt-in access token for the observation store (Wire Contract v1).

Off by default, so same-origin connectors keep working. With ``FRONTIER_OBS_REQUIRE_TOKEN=1`` a
random secret is created once in the git-ignored ``.diagnostics/`` folder, reused after restarts and
required on every store route. Nothing here ever prints or returns the secret to an HTTP client.
"""

import hmac
import os
from pathlib import Path
import secrets
import threading
from typing import Any

import defect_catalog

REQUIRE_ENV = "FRONTIER_OBS_REQUIRE_TOKEN"
CLIENT_ENV = "FRONTIER_OBS_TOKEN"
HEADER = "X-Frontier-Obs-Token"
TOKEN_NAME = "observation_token"
DENIED = (
    f"missing or wrong {HEADER} header: set window.__FRONTIER_OBS_TOKEN__ in the HUD snippet "
    f"(or --token / {CLIENT_ENV} for the CLI) to the value in .diagnostics/{TOKEN_NAME}"
)
_LOCK = threading.Lock()


def required(env: Any = None) -> bool:
    return (env if env is not None else os.environ).get(REQUIRE_ENV) == "1"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def load_or_create(workspace: Path) -> str:
    """Return the workspace secret, creating it (owner-only file) when missing or empty."""
    path = defect_catalog.ensure_diagnostics_dir(Path(workspace)) / TOKEN_NAME
    with _LOCK:
        if not _read(path):
            tmp = path.with_name(f"{TOKEN_NAME}.{os.getpid()}.tmp")
            tmp.unlink(missing_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(secrets.token_urlsafe(32) + "\n")
            os.replace(tmp, path)
        return _read(path)  # re-read: if another process also created one, the file on disk wins


def authorized(workspace: Path, headers: dict[str, str], env: Any = None) -> bool:
    """True when no token is required or the (lower-cased) headers carry the right one."""
    if not required(env):
        return True
    expected, given = load_or_create(workspace), headers.get(HEADER.lower(), "")
    return bool(expected) and hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode("utf-8"))


def client_headers(token: str | None = None) -> dict[str, str]:
    """Header for CLI requests: explicit token, else ``FRONTIER_OBS_TOKEN``, else nothing."""
    value = (token or os.getenv(CLIENT_ENV, "")).strip()
    return {HEADER: value} if value else {}
