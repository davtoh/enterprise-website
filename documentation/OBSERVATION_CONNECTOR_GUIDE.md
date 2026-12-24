# Observation Connector Guide (Wire Contract v1)

This guide covers the **dev-only** `system-diagnostics` Wire Contract v1 connector exposed at `/api/diagnostics/*` inside `enterprise_website`.

Nothing captured through this connector is written to the Django database or shown to end users. All observation records, screenshots, capture requests, and optional tokens live strictly under `.diagnostics/` (gitignored).

---

## Pre-Run Verification

Run these checks before starting a live conformance session:

```bash
# 1. Verify Django configuration
python manage.py check

# 2. Verify connector and HUD middleware unit/contract tests
pytest tests/test_diagnostics_connector.py tests/test_diagnostics_hud_middleware.py -v
```

---

## Enabling Locally

Set `FRONTIER_DEBUG_OBSERVATIONS=1` in your local `.env` (or pass it inline when starting the dev server):

```bash
FRONTIER_DEBUG_OBSERVATIONS=1 python manage.py runserver 127.0.0.1:8000
```

When disabled (default/production), every `/api/diagnostics/*` route returns `404` JSON with `X-Diagnostics-Contract: 1`.

### Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `FRONTIER_DEBUG_OBSERVATIONS` | `0` | Enables `/api/diagnostics/*` and `DiagnosticHudMiddleware` when set to `1`. |
| `FRONTIER_OBS_REQUIRE_TOKEN` | `0` | When `1`, requires `X-Frontier-Obs-Token` on mutating and read routes (`/health` and `/hud.js` stay readable without a token). |
| `SYSTEM_DIAGNOSTICS_DIR` | unset | Optional override path to a `system-diagnostics` skill directory (or its `scripts/` subdirectory). |
| `FRONTIER_OBS_TOKEN` | unset | Client-side CLI environment variable read by `diagnose.py observations` when `--token` is omitted. |

---

## Hybrid Vendored Engine (Fresh Clones & Docker)

`enterprise_website/diagnostic_bridge.py` resolves the observation engine in strict priority order:

1. `SYSTEM_DIAGNOSTICS_DIR` (explicit environment override)
2. External skill directories (repo ancestors, `.claude/skills/system-diagnostics`, sibling `system-diagnostics`, `~/.gemini/config/skills/system-diagnostics`)
3. Vendored fallback at `enterprise_website/_diagnostics_vendor/scripts/`

Because the pure-stdlib engine and HUD assets are vendored inside the repository, fresh clones and Docker containers work out of the box without any external skill checkout.

- **Missing-engine guard:** If both external and vendored engines are absent while `FRONTIER_DEBUG_OBSERVATIONS=1` (for example, stripped in a downstream scaffolded site), `diagnostic_bridge.py` logs a **one-time** warning, returns `404` JSON with `X-Diagnostics-Contract: 1`, and `DiagnosticHudMiddleware` skips `<script>` injection.
- **Packaging scope:** `enterprise_website/_diagnostics_vendor/` is excluded from the standalone `create-enterprise-site` package (`pyproject.toml` only packages `create_enterprise_site*`, `plugin_registry`, and `plugin_registry.scaffolding*`).

### Re-Syncing the Vendored Copy

When updating the pinned Wire Contract v1 runtime from an upstream `system-diagnostics` checkout:

1. Copy the 17 stdlib-only Python modules from `<system-diagnostics>/scripts/` into `enterprise_website/_diagnostics_vendor/scripts/`:
   - 14 observation modules: `observation_routes.py`, `observation_assets.py`, `observation_requests.py`, `observation_screenshots.py`, `observation_fetch.py`, `observation_store.py`, `observation_token.py`, `observation_fields.py`, `observation_identity.py`, `observation_merge.py`, `observation_queries.py`, `observation_revisions.py`, `observation_traces.py`, `observation_perf.py`
   - 3 transitive dependencies: `defect_catalog.py`, `defect_reconcile.py`, `scaffold_templates.py`
2. Copy the 20 `hud_*.js` files from `<system-diagnostics>/assets/` into `enterprise_website/_diagnostics_vendor/assets/` (preserving the sibling `scripts/` + `assets/` layout so `observation_assets.ASSETS_DIR` resolves unchanged).
3. Update the pinned sync date in `enterprise_website/_diagnostics_vendor/README.md`.
4. Re-run `pytest tests/test_diagnostics_connector.py -v`.

---

## Dev-Only HUD Middleware & `/api/diagnostics/perf`

- **`DiagnosticHudMiddleware`** (`enterprise_website/diagnostic_hud.py`) is registered in `enterprise_website/settings/base.py` and is a strict no-op unless all four checks pass: `settings.DEBUG` is `True`, `FRONTIER_DEBUG_OBSERVATIONS=1`, `REMOTE_ADDR` is loopback, and `is_diagnostics_engine_available()` is `True`.
- **`DiagnosticsSafeRedirectMiddleware`** (`enterprise_website/diagnostic_hud.py`) wraps Wagtail's `RedirectMiddleware` in `enterprise_website/settings/base.py` so `404` responses carrying `X-Diagnostics-Contract: 1` never trigger `wagtailcore_site` redirect lookups (avoiding `500` on unmigrated dev SQLite DBs and eliminating DB queries when disabled).
- It injects `window.__FRONTIER_DEBUG__ = true;` (required by the HUD bootstrap guard) and `<script src="/api/diagnostics/hud.js" defer></script>` before `</body>` only on non-streaming `text/html` responses without `Content-Disposition: attachment`. JSON APIs and `StreamingHttpResponse` (such as `intelligent_tracker_hub` MJPEG streams) are untouched.
- If the request carries `X-Debug-Recording-Id`, the sanitized ID is attached to `request.debug_recording_id` and echoed on the response header for trace correlation.
- **`GET /api/diagnostics/perf`** (`enterprise_website/diagnostic_perf.py`) is gated by the same enabled, loopback, and optional token checks. It returns compact, secret-free JSON (`ts`, `uptime_s`, DB vendor + `DEBUG` query count/time, and Celery `configured`/`always_eager` flags) with `Cache-Control: no-store`.

---

## Optional Token Mode

For shared local machines or extra defense-in-depth on loopback:

1. Enable `FRONTIER_OBS_REQUIRE_TOKEN=1` alongside `FRONTIER_DEBUG_OBSERVATIONS=1`.
2. Ensure `.diagnostics/observation_token` exists (auto-created or managed by `observation_token`).
3. `/api/diagnostics/health` and `/api/diagnostics/hud.js` stay readable without a token.
4. All other routes (including `/api/diagnostics/perf` and `POST /api/diagnostics/observation`) require `X-Frontier-Obs-Token` matching the stored token (constant-time compare); missing/wrong tokens return `401 unauthorized`.
5. When `DiagnosticHudMiddleware` injects `hud.js` in token mode, it also emits `window.__FRONTIER_OBS_TOKEN__` inline so the browser HUD can authenticate on loopback pages.
6. Pass the token to CLI commands via `--token <value>` or the `FRONTIER_OBS_TOKEN` environment variable.

---

## Why Loopback/Token Auth Instead of HMAC-SHA256?

`intelligent_tracker_hub` endpoints verify `X-Tracker-Signature` (HMAC-SHA256) for external edge-device ingestion. `/api/diagnostics/*` intentionally **does not** use HMAC-SHA256 because:

- It is strictly a local dev tool bound to loopback (`127.0.0.1`, `::1`, `::ffff:127.0.0.1`), disabled by default, and protected by `@csrf_exempt` (global `CsrfViewMiddleware` would return HTML `403` to CLI clients).
- Wire Contract v1 clients (`hud.js`, `diagnose.py observations pull`, and `diagnose.py observations verify-connector`) authenticate with loopback gating plus the optional `X-Frontier-Obs-Token` header. Adding `X-Tracker-Signature` would break conformance with the contract and browser HUD.
- Route-specific read caps apply: `65537` bytes (64 KB + 1) on normal JSON routes so oversize bodies return `413 payload_too_large`, and `8 * 1024 * 1024 + 1` bytes (8 MiB + 1) on `POST /api/diagnostics/observations/{id}/screenshot` for base64 PNG uploads.

---

## Docker & Reverse-Proxy (`nginx/`) Loopback Note

The connector checks `request.META["REMOTE_ADDR"]` directly and **does not** trust `X-Forwarded-For` headers (which are trivially spoofable).

- **Bridge-networked Docker / `nginx/` reverse proxy:** Requests crossing a Docker bridge network or an `nginx/` proxy container arrive with the bridge or proxy IP as `REMOTE_ADDR`, so `/api/diagnostics/*` correctly returns `403 forbidden` without buffering the request body.
- **How to run conformance with Docker:** Either run the Django dev server locally on loopback (`127.0.0.1:8000`), use host networking on Linux, or run `verify-connector` / `pull` **inside** the container against `http://127.0.0.1:<port>`.

---

## Scenario Combinations Matrix

Replace `$DIAGNOSE` with the path to `system-diagnostics/scripts/diagnose.py` and `$APP_URL` with your running loopback base URL (for example, `http://127.0.0.1:8000`).

| Scenario / Objective | Mode / Inputs | Key Parameters | Exact Runnable Command |
| :--- | :--- | :--- | :--- |
| Conformance Check | Live loopback server | `--url $APP_URL` | `python "$DIAGNOSE" observations verify-connector --url $APP_URL` |
| Conformance (Token Mode) | `FRONTIER_OBS_REQUIRE_TOKEN=1` | `--url $APP_URL --token "$FRONTIER_OBS_TOKEN"` | `python "$DIAGNOSE" observations verify-connector --url $APP_URL --token "$FRONTIER_OBS_TOKEN"` |
| Pull into Temp Store | Isolated verification store | `--path /tmp/obs_check --url $APP_URL` | `python "$DIAGNOSE" observations pull --path /tmp/obs_check --url $APP_URL` |
| List Active Observations | Workspace `.diagnostics/` | `--status active` | `python "$DIAGNOSE" observations list --status active` |
| JSON Health Probe | Direct curl check | `GET /api/diagnostics/health` | `curl -i "$APP_URL/api/diagnostics/health"` |
| Perf Snapshot Probe | Dev server enabled | `GET /api/diagnostics/perf` | `curl -i "$APP_URL/api/diagnostics/perf"` |
| Dry-Run Write Probe | No DB or file mutation | `POST /api/diagnostics/observation?dry_run=1` | `curl -i -X POST "$APP_URL/api/diagnostics/observation?dry_run=1" -H "Content-Type: application/json" -d '{"kind":"note","page_path":"/","selector":"body","message":"smoke test"}'` |
