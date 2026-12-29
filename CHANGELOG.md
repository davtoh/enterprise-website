# Changelog

## [2026-12-29] fix: Step 3 M2: FR escapejs, vault delegation, json_script, CSRF, Nginx headers & hygiene (AUD-10, AUD-11, P2)
- **Type**: fix
- **Summary**: Hardened event_detail.html with delegated #archiveVaultBtn handling and createElement/textContent DOM updates; applied |escapejs via trans...as across audited JS/onblur templates and translated hardcoded SOC/CRM/ERP labels; replaced analytics_json|safe with analytics_data|json_script; added explicit CSRF/hx-headers to todo/index.html; removed dead util.js and upload_image_form.html; repeated security headers in Nginx /static/ and /media-files/; fixed PlaceholderManager.restore backreference bug with callable lambda.
- **Files** (18):
  - `crm/views/base.py`
  - `crm/templates/crm/analytics.html`
  - `crm/templates/crm/contact_list.html`
  - `crm/templates/crm/pipeline.html`
  - `erp/templates/erp/dashboard.html`
  - `erp/templates/erp/modules_overview.html`
  - `home/templates/home/contact.html`
  - `home/templates/home/index.html`
  - ... (+10 more)
- **Verification**: manage.py check (0 issues); plan_engine verify (200 passed); legacy tests test_crm/test_erp/test_todo/test_language_management (85 passed); live browser EN/FR check UNVERIFIED

## [2026-12-29] fix: Step 2 M2: Atomic ERP writes, CRM locking & post-send logging, distinct counts, safe redirects (AUD-15)
- **Type**: fix
- **Summary**: Wrapped StockMovement.save() and Invoice.save() in transaction.atomic() with bounded IntegrityError retry on invoice number generation; locked due CRM enrollments with select_for_update(skip_locked=True) and moved EmailDeliveryLog creation post-send reusing a pre-generated tracking_token; added distinct=True to SequenceListView annotations; validated POST next redirects via url_has_allowed_host_and_scheme in CRM and timezone_management views.
- **Files** (13):
  - `erp/models/catalog.py`
  - `erp/models/invoicing.py`
  - `crm/tasks.py`
  - `crm/views/sequences.py`
  - `crm/views/leads.py`
  - `timezone_management/views.py`
  - `tests/erp/test_products_and_inventory.py`
  - `tests/erp/test_invoices_and_pdf.py`
  - ... (+5 more)
- **Verification**: pytest tests/test_erp.py tests/test_crm.py tests/test_timezone_management.py -v (62 passed in 57.87s)

## [2026-12-28] security: Harden task_runner subprocess execution and 12-Factor config
- **Type**: security
- **Summary**: Removed shell=True from task_runner/tasks.py with real monotonic timeouts, bounded output deque, throttled progress broadcasts, and pipe cleanup; removed hardcoded secret/DB/localhost fallbacks from settings, docker-compose.yml, crm/tasks.py, and secret_keys.py (0600 perms); moved Flower port 5555 binding to docker-compose.override.yml; switched CRM broadcast tracking pixel URL to reverse('crm:email_tracking_pixel'); split task_runner view tests to stay under 350L.
- **Files** (9):
  - `crm/tasks.py`
  - `custom_tags/management/commands/secret_keys.py`
  - `docker-compose.yml`
  - `enterprise_website/settings/base.py`
  - `enterprise_website/settings/integrations.py`
  - `task_runner/tasks.py`
  - `tests/test_asgi_runtime_config.py`
  - `tests/test_task_runner.py`
  - ... (+1 more)
- **Verification**: pytest tests/test_task_runner.py tests/test_asgi_runtime_config.py tests/test_audit_auth_hardening.py tests/tracker/ -v (178 passed); pytest tests/test_task_runner_views.py tests/crm/test_tasks_and_utils.py -v (12 passed)

## [2026-12-28] security: Step 1 M2: Fail-Closed HMAC, Upload Validation & Outbound SSRF Defense
- **Type**: security
- **Summary**: Removed hardcoded INTELLIGENT_TRACKER_SECRET_KEY fallback; enforced canonical X-Tracker-Timestamp HMAC across all edge endpoints (removing dead request.user branches, raw shared-secret, and empty-body fallbacks); extracted shared intelligent_tracker_hub/api/_ssrf.py with INTELLIGENT_TRACKER_ALLOWED_HOSTS opt-in (blocking loopback, RFC1918, link-local, metadata, IPv4-mapped IPv6, DNS rebinds, and port mismatches); enforced allow_redirects=False and 3xx rejection in streaming and video archival; restricted video uploads to staff or digest-bound timestamped HMAC with extension/MIME/size validation; upgraded create_enterprise_site/fetcher.py to pre-connect _SafeHTTPSRedirectHandler and hardened git URL validation.
- **Files** (23):
  - `create_enterprise_site/fetcher.py`
  - `enterprise_website/settings/integrations.py`
  - `intelligent_tracker_hub/api/_telemetry.py`
  - `intelligent_tracker_hub/api/access_control.py`
  - `intelligent_tracker_hub/api/cameras.py`
  - `intelligent_tracker_hub/api/streaming.py`
  - `intelligent_tracker_hub/api/video_evidence.py`
  - `intelligent_tracker_hub/api/video_streaming.py`
  - ... (+15 more)
- **Verification**: pytest tests/tracker/test_ssrf_and_hmac_hardening.py tests/tracker/test_security_events.py tests/test_create_enterprise_site_cli.py -v (74 passed)

## [2026-12-26] feat: Complete Step 3: Media Referrer-Policy, Tracker Retry UX, and Dead-Model Hygiene
- **Type**: feat
- **Summary**: Updated intelligent_tracker_hub dashboard partials with dynamic LIVE/SIM/DEGRADED status banner, Retry Live Feed controls, and i18n labels without ?mock=1 onerror lock-in; extracted tracker status JS partial under 350L; aligned INTELLIGENT_TRACKER_SECRET_KEY and optional INTELLIGENT_TRACKER_BASE_URL across integration guide, .env.example, and docker-compose.yml (empty defaults); removed unused LayoutLanguages model/form with migration 0002_delete_layoutlanguages; resolved OBS-007 and OBS-008.
- **Files** (11):
  - `.env.example`
  - `docker-compose.yml`
  - `documentation/INTELLIGENT_TRACKER_INTEGRATION_GUIDE.md`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_camera_modal.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_matrix_toolbar.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_telemetry_scripts.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_video_matrix.html`
  - `language_management/models.py`
  - ... (+3 more)
- **Verification**: pytest tests/test_video_gallery.py tests/test_video_gallery_views.py tests/tracker/ tests/test_asgi_runtime_config.py tests/test_theme_management.py -v (181 passed)

## [2026-12-26] fix: Remediate multi-theme header, dropdown, mobile collapse, and hero CTA parity (OBS-001-OBS-006)
- **Type**: fix
- **Summary**: Unified Bootstrap 5 header styling in @layer components with navbar-expand-xl, raised Tailwind and Minimal desktop breakpoints to 1280px with compact sizing and wordmark hiding below 1400px, fixed Minimal d-flex layer override and Alpine mobile drawer display, added .img-fluid to theme-adapter.css, anchored Minimal dropdowns left with dark hero banner and high-contrast CTA hover, and resolved OBS-001 through OBS-006.
- **Files** (7):
  - `static/css/theme-adapter.css`
  - `static/css/theme-tokens.css`
  - `templates/themes/bootstrap5/partials/header.html`
  - `templates/themes/minimal/partials/header.html`
  - `templates/themes/minimal/partials/styles.html`
  - `templates/themes/tailwind/partials/header.html`
  - `tests/test_theme_layout.py`
- **Verification**: pytest tests/test_theme_management.py tests/test_theme_layout.py -v (44 passed); headless CDP matrix 36/36 OK

## [2026-12-26] feat: Unified ASGI WebSocket entrypoint, SQLite WAL/timeout, request error logging & OBS-009 closure
- **Type**: feat
- **Summary**: Mounted AuthMiddlewareStack(URLRouter(task_runner.routing.websocket_urlpatterns)) under websocket in enterprise_website/asgi.py to match routing.py and Dockerfile CMD; configured SQLite timeout=20 with WAL/NORMAL pragmas and env-configurable DB_CONN_MAX_AGE (default 60) for non-SQLite databases; added console handler to django.request ERROR logging; added tests/test_asgi_runtime_config.py; resolved OBS-009.
- **Files** (4):
  - `enterprise_website/asgi.py`
  - `enterprise_website/settings/storage.py`
  - `enterprise_website/settings/integrations.py`
  - `tests/test_asgi_runtime_config.py`
- **Verification**: pytest tests/test_asgi_runtime_config.py tests/tracker/ tests/test_task_runner.py -v (123 passed); pytest -q (605 passed)

## [2026-12-20] feat: Phase E5 M3: TrackerDB offline sync engine, VMS SOC camera modal & HUD, and zero inline styles
- **Type**: feat
- **Summary**: Implemented standalone pure-stdlib TrackerDB and EdgeSyncClient (edge_sync.py + _edge_db_schema.py) matching INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md with ETag 304 delta-sync, ANPR/tag/512-d cosine offline auth, and idempotent outbox flush. Upgraded VMS SOC dashboard with CameraUpsertView (#cameraUpsertModal), unified canvas HUD overlays (zones, tripwires, ground_pos), hash routing, and zero inline styles across SOC templates and admin.py via soc.css. Added 8 tests in tests/tracker/test_edge_sync.py and marked Phase E5 Completed in INTELLIGENT_TRACKER_INTEGRATION_PLAN.md.
- **Files** (15):
  - `INTELLIGENT_TRACKER_INTEGRATION_PLAN.md`
  - `intelligent_tracker_hub/admin.py`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/base_security.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_events_table.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_gate_access_log.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_matrix_toolbar.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_telemetry_scripts.html`
  - `intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_video_matrix.html`
  - ... (+7 more)
- **Verification**: pytest tests/test_intelligent_tracker_hub.py tests/tracker/ (111 passed); pytest tests/tracker/test_edge_sync.py (8 passed post-split); manage.py check (0 issues); diagnose.py audit (PASS)

## [2026-12-20] feat: Phase E5 Milestone 2: Edge REST Telemetry Bridge, streaming.py Modularity Paydown & Idempotent queue_id Outbox Flush
- **Type**: feat
- **Summary**: Extracted pure telemetry normalization, SSRF-safe URL builder, and synthetic fallback builders into intelligent_tracker_hub/api/_telemetry.py; decomposed streaming.py (205L) and added LiveTelemetryStreamApiView upstream edge polling with synthetic fallback; added optional queue_id idempotency to SecurityAccessIngestSerializer and SecurityAccessIngestApiView returning 200 OK replay without duplicate logs or emails.
- **Files** (5):
  - `intelligent_tracker_hub/api/_telemetry.py`
  - `intelligent_tracker_hub/api/streaming.py`
  - `intelligent_tracker_hub/api/access_control.py`
  - `intelligent_tracker_hub/serializers.py`
  - `tests/tracker/test_phase_e5_alignment.py`
- **Verification**: manage.py check (0 issues); diagnose.py audit PASS on all 5 files; plan_engine.py verify pytest tests/test_intelligent_tracker_hub.py tests/tracker/ (104 passed in 174.90s)

## [2026-12-20] feat: Phase E5 M1: Modularity Paydown & Timestamped HMAC WebhookDispatcher
- **Type**: feat
- **Summary**: Split models.py (421L->294L) into models_access.py with zero migration drift, decomposed oversized functions in notifications.py, views.py, api/cameras.py, and api/whitelist_sync.py, added X-Tracker-Timestamp replay validation + WebhookDispatcher in security.py and api/_helpers.py wired across all webhook/sync/access/heartbeat endpoints, and added tests/tracker/test_phase_e5_alignment.py.
- **Files** (12):
  - `intelligent_tracker_hub/models.py`
  - `intelligent_tracker_hub/models_access.py`
  - `intelligent_tracker_hub/notifications.py`
  - `intelligent_tracker_hub/views.py`
  - `intelligent_tracker_hub/security.py`
  - `intelligent_tracker_hub/api/_helpers.py`
  - `intelligent_tracker_hub/api/cameras.py`
  - `intelligent_tracker_hub/api/whitelist_sync.py`
  - ... (+4 more)
- **Verification**: pytest tests/test_intelligent_tracker_hub.py tests/tracker/ -v (100 passed); makemigrations --check --dry-run (No changes); diagnose.py audit PASS on all 12 M1 files

## [2026-11-19] feat: Milestone 18.3: CI Package Build, Executable Docs & Sign-Off
- **Type**: feat
- **Summary**: Added editable CLI install and smoke test to GitHub Actions CI, documented create-enterprise-site quickstart and Scenario Combinations Matrix in README.md and documentation/create_site.md, marked Milestone 18 complete in milestone_plan.md, and added pyproject/version/doc-flag-parity tests.
- **Files** (5):
  - `.github/workflows/ci.yml`
  - `README.md`
  - `documentation/create_site.md`
  - `milestone_plan.md`
  - `tests/test_create_enterprise_site_cli.py`
- **Verification**: .venv/Scripts/python.exe -m pytest tests/test_create_enterprise_site_cli.py tests/test_create_site.py tests/test_create_site_command.py
