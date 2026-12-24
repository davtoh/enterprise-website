# Implementation Plan: Enterprise Website Observation Connector (Wire Contract v1)

**Status:** Draft (Pending Approval)
**Slug:** `observations_connector`
**Architecture Tier:** Tier 2 — Frontier SOTA (Hybrid: Django Wire Contract v1 bridge + vendored stdlib engine + 8 MiB screenshot cap + dev-only HUD middleware + optional `/api/diagnostics/perf`)
**Related Upstream Plan:** `system_diagnostics_django_connector_and_install_ux` (finishing in the skills repo; `diagnose.py observations install --framework django` and `get_diagnostics_urlpatterns()` have landed in `observation-connector-contract.md`; this plan builds on that scaffolder and layers the Hybrid vendored fallback so fresh clones and Docker containers work out of the box)

---

## Goal & Architectural Invariants

Expose the `system-diagnostics` **Wire Contract v1** debugging endpoints at `/api/diagnostics/*` inside `enterprise_website` so developers can capture HUD observations (`GET /api/diagnostics/hud.js`) and inspect or pull them from the CLI (`diagnose.py observations list` / `pull` / `verify-connector`).

### Non-Negotiable Invariants

1. **Dev-Only, Not a Product Feature:** Nothing is written to the Django database or shown to end users. All data lives strictly under `.diagnostics/` (gitignored).
2. **Wire Contract v1 Auth (No HMAC-SHA256):**
   - Disabled by default: routes answer `404` JSON unless `FRONTIER_DEBUG_OBSERVATIONS=1`.
   - Loopback only (`127.0.0.1`, `::1`, `::ffff:127.0.0.1`); anything else answers `403 forbidden` without buffering the request body.
   - Optional access token (`FRONTIER_OBS_REQUIRE_TOKEN=1` + `X-Frontier-Obs-Token`, constant-time compare); `/health` and `/hud.js` stay readable without a token.
   - Do **not** apply `intelligent_tracker_hub`'s HMAC-SHA256 (`X-Tracker-Signature`) on `/api/diagnostics/*`; that would break `hud.js`, `observations pull`, and `observations verify-connector`.
3. **Django Middleware & Routing Parity:**
   - Mount `api/diagnostics/<path:rest>` **before** `path("", include(wagtail_urls))` in `enterprise_website/urls.py` with **no trailing slash** so `CommonMiddleware` (`APPEND_SLASH`) does not redirect `POST /api/diagnostics/observation`.
   - Decorate the view with `@csrf_exempt` because global `CsrfViewMiddleware` would otherwise reject CLI/HUD mutating requests with HTML `403` (auth is enforced strictly by the env gate, loopback check, and optional token).
   - Every response carries `X-Diagnostics-Contract: 1`.
4. **Route-Aware Body Read Cap:** Cap normal JSON routes at `65537` bytes (64 KB + 1 so oversize bodies still return `413 payload_too_large`), and allow `8 * 1024 * 1024 + 1` bytes (8 MiB + 1) specifically on `POST /observations/{id}/screenshot` so PNG uploads (up to 5 MiB raw / ~6.7 MiB base64) are not truncated.
5. **Modularity Budgets:** Every new/touched file `< 350L` (soft) / `< 500L` (hard), classes `<= 12` methods, functions `<= 40L`, route handlers `<= 25L`.
6. **Hybrid Multi-Machine Portability & Missing-Engine Guard:**
   - Vendor the 14 stdlib-only runtime modules (`observation_routes.py`, `observation_assets.py`, `observation_requests.py`, `observation_screenshots.py`, `observation_fetch.py`, `observation_store.py`, `observation_token.py`, `observation_fields.py`, `observation_identity.py`, `observation_merge.py`, `observation_queries.py`, `observation_revisions.py`, `observation_traces.py`, `observation_perf.py`) under `enterprise_website/_diagnostics_vendor/scripts/` alongside the 20 `hud_*.js` assets under `enterprise_website/_diagnostics_vendor/assets/` (preserving the sibling `scripts/` + `assets/` layout so `observation_assets.ASSETS_DIR` resolves unchanged).
   - Resolution order in `diagnostic_bridge.py`: `SYSTEM_DIAGNOSTICS_DIR` (explicit override) -> external skill search paths (`repo ancestors`, `~/.claude/skills/`, sibling folder, `~/.gemini/config/skills/`) -> repo-vendored `enterprise_website/_diagnostics_vendor/scripts` fallback.
   - If the engine is still unavailable while `FRONTIER_DEBUG_OBSERVATIONS=1` (e.g., stripped in a scaffolded downstream project): return `404` JSON + `X-Diagnostics-Contract: 1`, log a **one-time** actionable warning, and suppress HUD injection in `DiagnosticHudMiddleware`.

### Scenario Combinations Matrix

| Scenario | Environment / Input | Expected Result |
| :--- | :--- | :--- |
| Disabled (default/prod) | `FRONTIER_DEBUG_OBSERVATIONS` unset or `0` | `404` JSON `not_found` + `X-Diagnostics-Contract: 1` |
| Non-loopback client | `REMOTE_ADDR="203.0.113.10"` | `403` JSON `forbidden` (body unread) |
| Token enabled, missing | `FRONTIER_OBS_REQUIRE_TOKEN=1`, no header | `401` JSON `unauthorized` (`/health`, `/hud.js` stay `200`) |
| Token enabled, valid | `FRONTIER_OBS_REQUIRE_TOKEN=1`, matching `X-Frontier-Obs-Token` | `200` / normal contract status |
| Health & HUD | `GET /api/diagnostics/health`, `GET /api/diagnostics/hud.js` | `200`, `contract_version: 1`, `Cache-Control: no-store` on HUD |
| Dry-run POST | `POST /api/diagnostics/observation?dry_run=1` (no CSRF token) | `200 {"dry_run": true, ...}` (no `APPEND_SLASH` redirect) |
| Invalid JSON / record | Malformed JSON or `{"kind": "bogus"}` | `400 invalid_json` / `400 invalid_record` |
| Oversize record | 70 KB JSON on `POST /api/diagnostics/observation` | `413 payload_too_large` |
| Wrong content type | `text/plain` on `POST /api/diagnostics/observation` | `415 unsupported_media_type` |
| Screenshot upload | `POST /api/diagnostics/observations/OBS-001/screenshot` (~2 MB base64 PNG) | `201` (not truncated at 64 KB) |
| HUD injection safety | `DEBUG=True`, enabled, loopback vs. JSON / MJPEG stream / prod / remote | Injected only on non-streaming loopback HTML when enabled |
| Fresh clone / no external skill | `SYSTEM_DIAGNOSTICS_DIR` unset, no `~/.claude` or `~/.gemini` skills | Works via vendored engine (`200` on `/health`, `/hud.js`, `POST /observation?dry_run=1`) |
| Engine missing while enabled | `FRONTIER_DEBUG_OBSERVATIONS=1`, vendored + external engines absent | `404` JSON + one-time warning logged + `DiagnosticHudMiddleware` skips `<script>` injection |
| HUD bootstrap gate | `DEBUG=True`, enabled, loopback HTML | Emits `window.__FRONTIER_DEBUG__ = true;` before `<script src="/api/diagnostics/hud.js" defer></script>` (required by `observation_assets.py` `_HEAD` guard) |
| Live conformance check | `diagnose.py observations verify-connector --url http://127.0.0.1:8000` | `CONFORMANT` (exit 0) |

---

## Milestone 1: Core Wire Contract v1 Bridge, URL Wiring & `.gitignore` Hygiene

**Active Execution Target.** Establishes the thin Django adapter over `observation_routes.handle`, mounts it cleanly before Wagtail, protects `.diagnostics/`, and verifies every Wire Contract v1 status code including 2 MB screenshot uploads.

- [x] **.gitignore**: Add `.diagnostics/` so local observations, screenshots, capture requests, and `observation_token` are never committed.
- [x] **enterprise_website/_diagnostics_vendor/{scripts/,assets/,README.md}**: Vendor the 14 stdlib-only `observation_*.py` runtime modules into `scripts/` and the 20 `hud_*.js` files into `assets/` (preserving sibling layout so `observation_assets.ASSETS_DIR` resolves unchanged). Document upstream source, pinned sync date, and refresh instructions in `README.md`. Confirm `create-enterprise-site` packaging scope is unaffected (`pyproject.toml` only packages `create_enterprise_site*` and `plugin_registry*`).
- [x] **enterprise_website/diagnostic_bridge.py**: Bootstrap from `diagnose.py observations install --path . --framework django --dest enterprise_website --write`, then layer the Hybrid lookup order (`SYSTEM_DIAGNOSTICS_DIR` -> external skill paths: repo ancestors, `~/.claude/skills/`, sibling folder, `~/.gemini/config/skills/` -> `enterprise_website/_diagnostics_vendor/scripts` fallback), expose `is_diagnostics_engine_available()`, log a **one-time** actionable warning and return `404` JSON + `X-Diagnostics-Contract: 1` when `FRONTIER_DEBUG_OBSERVATIONS=1` and no engine is found, enforce loopback check before reading `request.body`, apply the route-aware body cap (`65537` bytes default, `8 * 1024 * 1024 + 1` bytes for `POST /observations/{id}/screenshot`), wrap the view with `@csrf_exempt`, and return `HttpResponse` with all contract headers (`< 180L`).
- [x] **enterprise_website/urls.py**: Mount `urlpatterns = [*get_diagnostics_urlpatterns(), *urlpatterns]` (or `path("api/diagnostics/<path:rest>", ...)` via `get_diagnostics_urlpatterns()`) **before** `path("", include(wagtail_urls))` with no trailing slash.
- [x] **tests/test_diagnostics_connector.py**: Add unit and contract tests covering disabled `404`, vendored fallback when external skill paths are absent, `SYSTEM_DIAGNOSTICS_DIR` override precedence, one-time warning + `404` when engine is unavailable while enabled, non-loopback `403` (including verifying body is not read), optional token `401`/`200` (with `/health` and `/hud.js` open), `dry_run=1`, invalid JSON/record `400`, oversize `413`, wrong MIME `415`, `GET /observations`, unknown ID `404`, `GET /hud.js`, CSRF exemption, no `APPEND_SLASH` redirect, `X-Diagnostics-Contract: 1` header parity, and >64 KB screenshot upload.
- [x] **Verification**: Run `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" audit --path enterprise_website/diagnostic_bridge.py enterprise_website/urls.py tests/test_diagnostics_connector.py`, then `pytest tests/test_diagnostics_connector.py -v` (invoked with the repo's active `.venv` Python).

**Suggested Commit (Milestone 1):** `feat(diagnostics): add Wire Contract v1 Django observation connector`

---

## Milestone 2: Dev-Only `DiagnosticHudMiddleware`, Trace Correlation & Optional `/api/diagnostics/perf`

*Deferred to Next Turn / Milestone.* Adds zero-template-churn HUD loading across Bootstrap 5, Tailwind, Minimal, Wagtail, and Unfold Admin pages without touching any template files, plus optional read-only server perf metrics.

- [x] **enterprise_website/diagnostic_hud.py**: Create `DiagnosticHudMiddleware` (`< 120L`) that is a strict no-op unless `settings.DEBUG` is `True`, `FRONTIER_DEBUG_OBSERVATIONS=1`, `REMOTE_ADDR` is loopback, **and** `is_diagnostics_engine_available()` is `True`. For non-streaming `text/html` responses, inject `window.__FRONTIER_DEBUG__ = true;` (required by `observation_assets.py` `_HEAD` guard) plus `<script src="/api/diagnostics/hud.js" defer></script>` before `</body>` (case-insensitive), updating `Content-Length` if set; emit `window.__FRONTIER_OBS_TOKEN__` inline snippet **only** when `FRONTIER_OBS_REQUIRE_TOKEN=1` and a token exists. Record `X-Debug-Recording-Id` on the request/trace hook when present.
- [x] **enterprise_website/settings/base.py**: Register `enterprise_website.diagnostic_hud.DiagnosticHudMiddleware` in `MIDDLEWARE` (safe no-op when disabled or `DEBUG=False`).
- [x] **enterprise_website/diagnostic_perf.py**: Add optional read-only `GET /api/diagnostics/perf` payload helper (`< 100L`) returning compact JSON metrics (process uptime, active Django DB vendor & recent query count/time when `DEBUG`, Celery eager/configured flag) with zero secrets or PII; dispatch it inside `enterprise_website/diagnostic_bridge.py` behind the same enabled/loopback/token gates.
- [x] **tests/test_diagnostics_hud_middleware.py**: Test HTML injection when enabled on loopback (including verifying `window.__FRONTIER_DEBUG__ = true;` is emitted before `hud.js`), zero injection when disabled/`DEBUG=False`/remote/`application/json`/`StreamingHttpResponse` (protecting `intelligent_tracker_hub` MJPEG streams) or when `is_diagnostics_engine_available()` is `False`, token snippet gating, `X-Debug-Recording-Id` header passthrough, and `GET /api/diagnostics/perf` shape and gating.
- [x] **Verification**: Run `diagnose.py audit` on touched files and `pytest tests/test_diagnostics_hud_middleware.py tests/test_diagnostics_connector.py -v`.

**Suggested Commit (Milestone 2):** `feat(diagnostics): add dev-only HUD middleware and perf endpoint`

---

## Milestone 3: Documentation, Live Conformance Verification & Sign-Off

*Deferred to Next Turn / Milestone.* Documents dev configuration, proves live conformance against the running Django dev server, and records changelog/regression sign-off.

- [x] **.env.example**: Document commented dev-only defaults (`FRONTIER_DEBUG_OBSERVATIONS=0`, `FRONTIER_OBS_REQUIRE_TOKEN=0`, `SYSTEM_DIAGNOSTICS_DIR=`).
- [x] **documentation/OBSERVATION_CONNECTOR_GUIDE.md**: Write concise setup and CLI guide covering enabling locally, how the Hybrid vendored engine makes fresh clones and Docker work out of the box, how to re-sync `enterprise_website/_diagnostics_vendor/` from `system-diagnostics`, optional token mode, why Wire Contract v1 uses loopback/token instead of HMAC-SHA256 (`intelligent_tracker_hub`), Docker/reverse-proxy (`nginx/`) `REMOTE_ADDR` loopback note (host-to-container bridge IPs receive `403` unless routed on loopback / host-networked), and `verify-connector` / `pull` recipes.
- [x] **Live Conformance Check**: Start local Django dev server with `FRONTIER_DEBUG_OBSERVATIONS=1`, run `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" observations verify-connector --url http://127.0.0.1:8000` (expect `CONFORMANT`) and `observations pull --url http://127.0.0.1:8000` into an isolated temp store.
- [x] **CHANGELOG.md**: Record milestone completion via `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" changelog add`.
- [x] **enterprise_website/diagnostic_hud.py & enterprise_website/settings/base.py**: Add `DiagnosticsSafeRedirectMiddleware` wrapping Wagtail's `RedirectMiddleware` so Wire Contract v1 responses (`X-Diagnostics-Contract: 1`) never trigger `wagtailcore_site` redirect lookups on `404` (prevents `500` on unmigrated DBs and avoids DB hits when disabled).
- [x] **enterprise_website/settings/integrations.py**: Set `LOGGING['disable_existing_loggers'] = False` so `configure_logging()` does not silently disable module-level loggers such as `enterprise_website.diagnostic_bridge`.
- [x] **tests/test_diagnostics_hud_middleware.py**: Add regression tests verifying `DiagnosticsSafeRedirectMiddleware` skips Wagtail lookup for `X-Diagnostics-Contract: 1` `404` responses while preserving normal `404` delegation.
- [x] **Full Verification**: Run `manage.py check`, `pytest tests/ -q` (full regression), and `diagnose.py scan --path .` (note: pre-existing failures outside touched files must be verified via `git log -n 3`).
