"""Bundles the DevTools observation HUD (assets/hud_*.js) into one script.

The asset files are plain ES5 fragments concatenated in a fixed order inside a wrapper that
enforces the gate: unless ``window.__FRONTIER_DEBUG__ === true`` the bundle returns immediately and
touches nothing (no listeners, DOM or timers). Python standard library only.

Wire notes the HUD relies on: observations carry an append-only ``traces[]`` (max 10; PATCH accepts
``add_trace`` / ``remove_trace`` by ``recording_id``, and the newest trace mirrors the legacy
``recording_id``/``window``/``timeline``); ``GET /observations`` accepts ``sort=recent|id_asc|id_desc``.
"""

from pathlib import Path

HUD_FILES = (
    "hud_core.js",
    "hud_styles.js",
    "hud_picker.js",
    "hud_recorder.js",
    "hud_drawer_render.js",
    "hud_followup.js",
    "hud_transfer.js",
    "hud_capture_xml.js",
    "hud_capture_forms.js",
    "hud_capture_diff.js",
    "hud_capture_look.js",
    "hud_capture_steps.js",
    "hud_capture.js",
    "hud_attach.js",
    "hud_links.js",
    "hud_parking.js",
    "hud_drawer_actions.js",
    "hud_requests.js",  # agent-requested captures (OBS-017): wraps H.buildPanel, polls /capture-requests
    "hud_perf.js",  # opt-in Perf Monitor (OBS-166): zero overhead while disabled
    "hud_drawer.js",  # last: installs the HUD, so everything above must already be defined
)
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

_HEAD = (
    "(function (win) {\n'use strict';\n"
    "if (win.__FRONTIER_DEBUG__ !== true || win.__FRONTIER_HUD__) { return; }\n"
    "var H = {};\n"
)
_TAIL = "\n})(window);\n"


def hud_bundle(assets_dir: Path | None = None) -> str:
    """Return the gated HUD script (LF newlines, UTF-8)."""
    base = Path(assets_dir) if assets_dir else ASSETS_DIR
    parts = [(base / name).read_text(encoding="utf-8").replace("\r\n", "\n") for name in HUD_FILES]
    return _HEAD + "\n".join(parts) + _TAIL
