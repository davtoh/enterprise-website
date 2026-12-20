# Implementation Plan: Enterprise Website Observation Connector (Wire Contract v1)

**Status:** Draft (Pending Approval)
**Slug:** `observations_connector`
**Architecture Tier:** Tier 2 — Frontier SOTA (Wire Contract v1 + 8 MiB screenshot cap + dev-only HUD middleware + optional `/api/diagnostics/perf`)
**Related Upstream Plan:** `system_diagnostics_django_connector_and_install_ux` (in the skills repo; this plan executes independently and can be reconciled after the upstream Django scaffolder ships)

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
| Live conformance check | `diagnose.py observations verify-connector --url http://127.0.0.1:8000` | `CONFORMANT` (exit 0) |

---

## Milestone 1: Core Wire Contract v1 Bridge, URL Wiring & `.gitignore` Hygiene

**Active Execution Target.** Establishes the thin Django adapter over `observation_routes.handle`, mounts it cleanly before Wagtail, protects `.diagnostics/`, and verifies every Wire Contract v1 status code including 2 MB screenshot uploads.

- [ ] **.gitignore**: Add `.diagnostics/` so local observations, screenshots, capture requests, and `observation_token` are never committed.
- [ ] **enterprise_website/diagnostic_bridge.py**: Create a thin Django Wire Contract v1 bridge (`< 180L`) that locates `system-diagnostics/scripts` via the shared candidate order (`SYSTEM_DIAGNOSTICS_DIR`, repo ancestors, user `.claude/skills/`, sibling folder, user `.gemini/config/skills/`), degrades to `404` JSON + `X-Diagnostics-Contract: 1` when the engine is absent or disabled, enforces loopback check before reading `request.body`, applies the route-aware body cap (`65537` bytes default, `8 * 1024 * 1024 + 1` bytes for `POST /observations/{id}/screenshot`), wraps the view with `@csrf_exempt`, and returns `HttpResponse` with all contract headers.
- [ ] **enterprise_website/urls.py**: Mount `path("api/diagnostics/<path:rest>", django_diagnostics_view, name="diagnostics_connector")` **before** `path("", include(wagtail_urls))` with no trailing slash.
- [ ] **tests/test_diagnostics_connector.py**: Add unit and contract tests covering disabled `404`, missing-engine fallback `404`, non-loopback `403` (including verifying body is not read), optional token `401`/`200` (with `/health` and `/hud.js` open), `dry_run=1`, invalid JSON/record `400`, oversize `413`, wrong MIME `415`, `GET /observations`, unknown ID `404`, `GET /hud.js`, CSRF exemption, no `APPEND_SLASH` redirect, `X-Diagnostics-Contract: 1` header parity, and >64 KB screenshot upload.
- [ ] **Verification**: Run `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" audit --path enterprise_website/diagnostic_bridge.py enterprise_website/urls.py tests/test_diagnostics_connector.py`, then `pytest tests/test_diagnostics_connector.py -v` (invoked with the repo's active `.venv` Python).

**Suggested Commit (Milestone 1):** `feat(diagnostics): add Wire Contract v1 Django observation connector`

---

## Milestone 2: Dev-Only `DiagnosticHudMiddleware`, Trace Correlation & Optional `/api/diagnostics/perf`

*Deferred to Next Turn / Milestone.* Adds zero-template-churn HUD loading across Bootstrap 5, Tailwind, Minimal, Wagtail, and Unfold Admin pages without touching any template files, plus optional read-only server perf metrics.

- [ ] **enterprise_website/diagnostic_hud.py**: Create `DiagnosticHudMiddleware` (`< 120L`) that is a strict no-op unless `settings.DEBUG` is `True`, `FRONTIER_DEBUG_OBSERVATIONS=1`, and `REMOTE_ADDR` is loopback. For non-streaming `text/html` responses, inject `<script src="/api/diagnostics/hud.js" defer></script>` before `</body>` (case-insensitive), updating `Content-Length` if set; emit `window.__FRONTIER_OBS_TOKEN__` inline snippet **only** when `FRONTIER_OBS_REQUIRE_TOKEN=1` and a token exists. Record `X-Debug-Recording-Id` on the request/trace hook when present.
- [ ] **enterprise_website/settings/base.py**: Register `enterprise_website.diagnostic_hud.DiagnosticHudMiddleware` in `MIDDLEWARE` (safe no-op when disabled or `DEBUG=False`).
- [ ] **enterprise_website/diagnostic_perf.py**: Add optional read-only `GET /api/diagnostics/perf` payload helper (`< 100L`) returning compact JSON metrics (process uptime, active Django DB vendor & recent query count/time when `DEBUG`, Celery eager/configured flag) with zero secrets or PII; dispatch it inside `enterprise_website/diagnostic_bridge.py` behind the same enabled/loopback/token gates.
- [ ] **tests/test_diagnostics_hud_middleware.py**: Test HTML injection when enabled on loopback, zero injection when disabled/`DEBUG=False`/remote/`application/json`/`StreamingHttpResponse` (protecting `intelligent_tracker_hub` MJPEG streams), token snippet gating, `X-Debug-Recording-Id` header passthrough, and `GET /api/diagnostics/perf` shape and gating.
- [ ] **Verification**: Run `diagnose.py audit` on touched files and `pytest tests/test_diagnostics_hud_middleware.py tests/test_diagnostics_connector.py -v`.

**Suggested Commit (Milestone 2):** `feat(diagnostics): add dev-only HUD middleware and perf endpoint`

---

## Milestone 3: Documentation, Live Conformance Verification & Sign-Off

*Deferred to Next Turn / Milestone.* Documents dev configuration, proves live conformance against the running Django dev server, and records changelog/regression sign-off.

- [ ] **.env.example**: Document commented dev-only defaults (`FRONTIER_DEBUG_OBSERVATIONS=0`, `FRONTIER_OBS_REQUIRE_TOKEN=0`, `SYSTEM_DIAGNOSTICS_DIR=`).
- [ ] **documentation/OBSERVATION_CONNECTOR_GUIDE.md**: Write concise setup and CLI guide covering enabling locally, optional token mode, why Wire Contract v1 uses loopback/token instead of HMAC-SHA256 (`intelligent_tracker_hub`), reverse-proxy (`nginx/`) `REMOTE_ADDR` note, and `verify-connector` / `pull` recipes.
- [ ] **Live Conformance Check**: Start local Django dev server with `FRONTIER_DEBUG_OBSERVATIONS=1`, run `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" observations verify-connector --url http://127.0.0.1:8000` (expect `CONFORMANT`) and `observations pull --url http://127.0.0.1:8000` into an isolated temp store.
- [ ] **CHANGELOG.md**: Record milestone completion via `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" changelog add`.
- [ ] **Full Verification**: Run `manage.py check`, `pytest tests/ -q` (full regression), and `diagnose.py scan --path .` (note: pre-existing failures outside touched files must be verified via `git log -n 3`).
