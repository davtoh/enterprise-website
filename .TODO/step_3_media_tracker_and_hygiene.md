# Step 3: YouTube Embeds (`OBS-008`), Intelligent-Tracker Base URL UX (`OBS-007`) & Hygiene

**Parent Master Roadmap:** `audit_remediation_master_roadmap` (Milestone 3 of 3)
**Source:** 2026-12-26 audit (`OBS-007`, `OBS-008`), `docs/ARCHITECTURE.md` §2.1 & §2.3, and read-only codebase sweep.

**Locked Decisions & Scope Notes:**
1. **`OBS-008` (YouTube Error 153):** `video_gallery/utils.py` URL parsing is already healthy. Error 153 is caused by triple `Referer` stripping (`SECURE_REFERRER_POLICY` unset -> `'same-origin'`, `nginx/templates/default.conf.template` hardcoded `"same-origin"`, and 3 `video_gallery` `<iframe>` tags missing `referrerpolicy`). Align all three to `strict-origin-when-cross-origin`.
2. **`OBS-007` (Tracker Base URL & Secret Alignment):** Add optional `INTELLIGENT_TRACKER_BASE_URL` (default `""`, zero hardcoded host/port fallback in Python), preserve explicit per-camera `Camera.stream_url` overrides, align `INTELLIGENT_TRACKER_SECRET_KEY` docs/fallbacks (removing stale `TRACKER_SHARED_SECRET` references), and keep `?mock=1` supported on the API endpoint for tests/preview while removing permanent `onerror` `?mock=1` lock-in in `_video_matrix.html`.
3. **UI Component Reuse:** Modify existing partials (`_matrix_toolbar.html`, `_video_matrix.html`, `_camera_modal.html`, `_telemetry_scripts.html`) in place rather than adding new modals or duplicate controls. All new UI strings use `{% trans %}` / `gettext as _`.
4. **Out of Scope (`OBS-010`):** HUD MPA persistence belongs in the `system-diagnostics` / skills repo per the 1-Repo-Per-Plan Placement Rule and stays open there.

## Scenario Combinations Matrix

| Scenario # | Layer / Feature | Input / Condition | Expected Result | Verifier |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | `OBS-008` Django & Nginx | `GET /media/` + inspect `nginx/templates/default.conf.template` | `SECURE_REFERRER_POLICY` and Nginx `Referrer-Policy` are both `strict-origin-when-cross-origin` | `pytest tests/test_video_gallery_views.py -v` |
| **S2** | `OBS-008` Embed Iframes | Player modal, HTMX modal content, and `VideoItemAdmin.embed_player_preview` | All 3 `<iframe>` tags render `referrerpolicy="strict-origin-when-cross-origin"` | `pytest tests/test_video_gallery.py tests/test_video_gallery_views.py -v` |
| **S3** | `OBS-007` Base URL & Precedence | `INTELLIGENT_TRACKER_BASE_URL` unset vs set; `Camera.stream_url` empty/`mock://` vs explicit URL | Explicit `stream_url` wins; otherwise derives from base URL (SSRF metadata hosts blocked); empty base URL falls back cleanly to simulation | `pytest tests/tracker/ -v` |
| **S4** | `OBS-007` API & Fallback Honesty | Upstream unreachable vs `?mock=1` explicit query | `?mock=1` returns `synthetic-mock`; unreachable live URL falls back gracefully without locking browser `img.src` to `?mock=1` | `pytest tests/tracker/ -v` |
| **S5** | `OBS-007` Dashboard UX & Docs | `/security/#cameras` toolbar/tile/modal + `.env.example` + integration guide | Dynamic `SIM`/`LIVE`/`DEGRADED` status banner with retry control; zero stale `TRACKER_SHARED_SECRET` docs | `pytest tests/tracker/ -v` |
| **S6** | Hygiene & Migrations | `LayoutLanguages` removed + `language_management` migration | Clean migration state with zero dangling references | `pytest tests/ -k "language or video_gallery or tracker" -v` |

## Pre-Flight Notes (Budgets & Signatures)
- All target files are currently `< 350L` (`intelligent_tracker_hub/views.py`: `290L`, `video_gallery/models.py`: `254L`, `intelligent_tracker_hub/api/streaming.py`: `238L`, `_telemetry_scripts.html`: `233L`, `intelligent_tracker_hub/security.py`: `177L`, `intelligent_tracker_hub/api/_telemetry.py`: `160L`, `video_gallery/admin.py`: `148L`, `video_gallery/utils.py`: `148L`, `enterprise_website/settings/integrations.py`: `126L`, `enterprise_website/settings/security.py`: `72L`, `intelligent_tracker_hub/plugin.py`: `41L`, `language_management/models.py`: `25L`).
- Keep `views.py` `< 350L` by placing tracker URL/status helpers in `intelligent_tracker_hub/api/_telemetry.py` (new helpers `<= 40L` each).
- Before editing M2/M3, check `git grep -n "LayoutLanguages"` and `git grep -n "LIVE SOC FEED"` to ensure zero regressions.

## Milestone 1: YouTube Embeds & Triple `Referrer-Policy` Fix (`OBS-008`)

- [x] **enterprise_website/settings/security.py**: Configure `SECURE_REFERRER_POLICY = os.getenv("SECURE_REFERRER_POLICY", "strict-origin-when-cross-origin")` alongside `X_FRAME_OPTIONS` and `SECURE_CONTENT_TYPE_NOSNIFF`.
- [x] **nginx/templates/default.conf.template**: Update `add_header Referrer-Policy` from `"same-origin"` to `"strict-origin-when-cross-origin"`.
- [x] **video_gallery/templates/video_gallery/partials/player_modal.html**: Add `referrerpolicy="strict-origin-when-cross-origin"` to `iframe#modalIframePlayer`.
- [x] **video_gallery/templates/video_gallery/partials/player_modal_content.html**: Add `referrerpolicy="strict-origin-when-cross-origin"` to the embed `<iframe>`.
- [x] **video_gallery/admin.py**: Add `referrerpolicy="strict-origin-when-cross-origin"` to the `<iframe>` in `VideoItemAdmin.embed_player_preview`.
- [x] **tests/test_video_gallery_views.py**: Add assertions for `SECURE_REFERRER_POLICY`, HTTP `Referrer-Policy` response header on `/media/`, Nginx template directive, and `referrerpolicy` on all 3 rendered iframes.

Verifier: `pytest tests/test_video_gallery.py tests/test_video_gallery_views.py -v`

## Milestone 2: Intelligent-Tracker Base URL, Secret Alignment & Backend Tests (`OBS-007`)

*Deferred to Next Turn / Milestone*

- [x] **enterprise_website/settings/integrations.py**: Add `INTELLIGENT_TRACKER_BASE_URL = os.getenv("INTELLIGENT_TRACKER_BASE_URL", "").strip().rstrip("/")` (empty default, zero hardcoded host/port) and align `INTELLIGENT_TRACKER_SECRET_KEY` fallback/comment contract.
- [x] **intelligent_tracker_hub/security.py**: Align `get_tracker_secret_key()` fallback handling with `settings/integrations.py` and keep `intelligent_tracker_hub/plugin.py` `settings_defaults` consistent (no mismatched literal fallback strings).
- [x] **intelligent_tracker_hub/api/_telemetry.py**: Add `get_tracker_base_url()`, `resolve_camera_stream_url(camera)`, and `build_tracker_status_summary(cameras)` helpers (per-camera `stream_url` overrides global base URL; preserve SSRF link-local/metadata blocking).
- [x] **intelligent_tracker_hub/api/streaming.py**: Wire `resolve_camera_stream_url(camera)` into `LiveStreamProxyApiView.get` and `LiveTelemetryStreamApiView.get` (preserving explicit `?mock=1` query behavior for tests/previews) and keep `X-Stream-Source` accurate.
- [x] **intelligent_tracker_hub/views.py**: Stop defaulting new cameras to silent `mock://` when `INTELLIGENT_TRACKER_BASE_URL` is configured, and pass tracker base URL/connection status context (via `_telemetry.py` helpers) into `SecurityDashboardView.get_context_data`.
- [x] **tests/tracker/test_tracker_config_and_ux.py**: Add tests for `INTELLIGENT_TRACKER_BASE_URL` unset vs set, per-camera override precedence, SSRF metadata blocking, `?mock=1` API compatibility, unreachable fallback reporting, and aligned secret env defaults.

Verifier: `pytest tests/tracker/ -v`

## Milestone 3: Dashboard Retry UX, Docs, Dead-Model Hygiene, Browser Check & Closure

*Deferred to Next Turn / Milestone*

- [ ] **intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/**: Update `_matrix_toolbar.html`, `_video_matrix.html`, `_camera_modal.html`, and `_telemetry_scripts.html` to render dynamic `LIVE`/`SIM`/`DEGRADED` status banner with retry button (removing permanent `onerror` `?mock=1` lock-in) and i18n-wrapped labels (`{% trans %}`).
- [ ] **documentation/INTELLIGENT_TRACKER_INTEGRATION_GUIDE.md**: Replace stale `TRACKER_SHARED_SECRET` references with `INTELLIGENT_TRACKER_SECRET_KEY`, document optional `INTELLIGENT_TRACKER_BASE_URL`, and update `.env.example` plus `docker-compose.yml` env forwarding (empty defaults only).
- [ ] **language_management/models.py**: Remove dead `LayoutLanguages` / `LayoutLanguagesForm` (verified unused outside `0001_initial.py`) and add `language_management/migrations/0002_delete_layoutlanguages.py`.
- [ ] **Real-browser verification**: Inspect `$APP_URL/media/` (iframe `referrerpolicy` + `Referrer-Policy` header) and `$APP_URL/security/#cameras` (`SIM`/`LIVE` banner & retry control without `?mock=1` lock-in); report `UNVERIFIED` for live external YouTube playback or unreachable tracker node if unavailable.
- [ ] **Observations closure**: Close `OBS-007` and `OBS-008` via `diagnose.py observations resolve --path .` and confirm only out-of-repo `OBS-010` remains open via `diagnose.py observations list --path .`.
- [ ] **CHANGELOG.md**: Record master/step completion via `diagnose.py changelog add` after running full regression checks (`test_video_gallery*`, `tests/tracker/`, `test_asgi_runtime_config.py`, `test_theme_management.py`, `makemigrations --check --dry-run`).

Verifier: `pytest tests/test_video_gallery.py tests/test_video_gallery_views.py tests/tracker/ tests/test_asgi_runtime_config.py tests/test_theme_management.py -v`
