# Master Roadmap: Audit Remediation (Runtime, Multi-Theme UI, Media & Tracker)

**Source:** `/frontier-architect audit` (2026-12-26), triaged observations `OBS-001`–`OBS-010`, and empirical cross-layer code audit documented in `docs/ARCHITECTURE.md` §2.3.

**Locked Decisions:**
1. Full prioritized roadmap sequence: `M1` (P0 Daphne/ASGI & Security) -> `M2` (Multi-Theme UI `OBS-001`–`OBS-006`) -> `M3` (YouTube `OBS-008`, Tracker `OBS-007` & Hygiene).
2. `OBS-007`: Add optional `INTELLIGENT_TRACKER_BASE_URL` env setting + UI connection status/retry banner (preserving per-camera `stream_url` override) and align secret env-var naming/docs.
3. `OBS-009`: Convert ASGI streaming generators to async generators, unify `enterprise_website/asgi.py` with `enterprise_website/routing.py` WebSockets, enable SQLite WAL/timeout + Postgres `CONN_MAX_AGE`, and surface `django.request` ERROR logs on console.
4. `OBS-010` (Cross-Repo): HUD `Record`/`Perf` state persistence across Django MPA navigations belongs in the `system-diagnostics` / skills repo per the 1-Repo-Per-Plan Placement Rule; this repo only re-syncs `_diagnostics_vendor/` after that fix lands.

## Scenario Combinations Matrix

| Scenario # | Layer / Theme | Target / Condition | Expected Result | Verifier |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | ASGI / Daphne (`OBS-009`) | Live MJPEG & MP4 range streams + client disconnect | Incremental async chunks without `list()` buffering; clean task cancel; invalid `Range` returns `416`; remote download caps size | `pytest tests/tracker/test_streaming_async.py -v` |
| **S2** | Security Auth | Anonymous/non-staff vs staff vs HMAC edge ingest | Anonymous/non-staff receive `403` on Security Hub ViewSets & rejected WS connect; staff & valid HMAC succeed | `pytest tests/tracker/test_security_api_permissions.py tests/test_task_runner.py -v` |
| **S3** | Multi-Theme UI (`OBS-001`–`OBS-006`) | `bootstrap5`, `tailwind`, `minimal` in EN & FR (`768px`, `1024px`, `1280px`) | Single-line aligned nav items, zero header overflow/collision, trigger-anchored dropdowns, visible `.btn-hero-cta:hover` | `pytest tests/test_theme_management.py -v` |
| **S4** | Media Embeds (`OBS-008`) | `/media/` YouTube embed modal & admin preview + Nginx config | `strict-origin-when-cross-origin` across `SECURE_REFERRER_POLICY`, Nginx template, and all 3 `<iframe>` tags | `pytest tests/test_video_gallery.py -v` |
| **S5** | Tracker Config (`OBS-007`) | `INTELLIGENT_TRACKER_BASE_URL` unset vs set, reachable vs down | Clear `SIM`/`LIVE` banner with retry (no permanent `?mock=1` lock-in); per-camera override preserved; aligned env var docs | `pytest tests/tracker/ -v` |

## Milestone 1: P0 Daphne/ASGI Async Streaming, WebSockets, SQLite & Security Hub API Auth

Child Plan: step_1_asgi_runtime_and_security_hardening

- [ ] **intelligent_tracker_hub/api/streaming.py**: Convert MJPEG generators to cancellation-safe async generators with context-managed HTTP streaming (`OBS-009`).
- [ ] **intelligent_tracker_hub/api/video_streaming.py**: Convert file/edge stream generators to async generators, return `416` on invalid `Range`, cap remote downloads, and remove `AllowAny` on archive view (`OBS-009`).
- [ ] **intelligent_tracker_hub/api/**: Lock down `CameraViewSet`, `VisitorAccessLogViewSet`, `SecurityEventViewSet`, `SecurityAuditLogViewSet`, and `task_runner/consumers.py` with explicit staff auth while preserving HMAC edge ingest.
- [ ] **enterprise_website/asgi.py**: Mount `websocket` routing matching `enterprise_website/routing.py`, configure SQLite WAL/timeout and `CONN_MAX_AGE` in `enterprise_website/settings/storage.py`, and route `django.request` ERROR logs to console.

Verifier: `pytest tests/tracker/ tests/test_task_runner.py tests/test_asgi_runtime_config.py -v`

## Milestone 2: Multi-Theme Header, Dropdown & Hero CTA Parity

*Deferred to Next Turn / Milestone — create child plan `step_2_multitheme_ui_remediation` after Milestone 1 review gate.*

Scope: Fix `OBS-001`–`OBS-006` across `templates/themes/bootstrap5/`, `templates/themes/tailwind/`, `templates/themes/minimal/`, `static/css/theme-tokens.css`, `static/css/theme-adapter.css`, and `static/css/main.css` `#header` layering, paired with automated CSS/template checks and a real-browser CDP/Playwright check across EN and FR viewports.

Child Plan: step_2_multitheme_ui_remediation

Verifier: `pytest tests/test_theme_management.py -v`

## Milestone 3: YouTube Embeds, Intelligent-Tracker Base URL UX & Hygiene

*Deferred to Next Turn / Milestone — create child plan `step_3_media_tracker_and_hygiene` after Milestone 2 review gate.*

Scope: Fix `OBS-008` (triple `Referrer-Policy: strict-origin-when-cross-origin` across `enterprise_website/settings/security.py`, `nginx/templates/default.conf.template`, and all 3 `video_gallery` iframes), fix `OBS-007` (optional `INTELLIGENT_TRACKER_BASE_URL` env var, connection status/retry banner without permanent `?mock=1` lock-in, aligned `INTELLIGENT_TRACKER_SECRET_KEY` docs/fallbacks), and resolve `OBS-007`/`OBS-008`.

Child Plan: step_3_media_tracker_and_hygiene

Verifier: `pytest tests/test_video_gallery.py tests/tracker/ -v`
