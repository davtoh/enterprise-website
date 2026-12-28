# Master Roadmap: Security, Scaffolding Parity & Multi-Theme Remediation

**Source:** `/frontier-architect audit` (2026-12-27), empirical 3-layer code audit documented in `docs/ARCHITECTURE.md` §2.4, and closed predecessor `audit_remediation_master_roadmap` (`OBS-001`–`OBS-009`).

**Related plan (skills repo):** `hud_mpa_session_persistence` (handles cross-repo `OBS-010`: HUD `Record`/`Perf` persistence across Django MPA navigations; this repo re-syncs `_diagnostics_vendor/` after that plan lands).

**Locked Decisions:**
1. Full 3-track remediation sequence: `M1` (P0/P1 Auth, API, SSRF, `task_runner` & 12-Factor) -> `M2` (Scaffolding Parity & ERP/CRM Data Integrity) -> `M3` (Lightweight Vanilla/Alpine Multi-Theme Compatibility Shim, FR `|escapejs`, Delegation & Hygiene).
2. `AUD-07`: Fix `tailwind` and `minimal` theme modals, dropdowns, and collapse using a lightweight Vanilla/Alpine compatibility shim + `@layer adapter` CSS (zero Bootstrap JS dependency).
3. Ledger & Docs: Closed `audit_remediation_master_roadmap` (`OBS-001`–`OBS-009`), refreshed `docs/ARCHITECTURE.md` and `AGENTS.md`, and left `OBS-010` as `triaged` cross-repo reference.

## Scenario Combinations Matrix

| Scenario # | Layer / Track | Target / Condition | Expected Result | Verifier |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | Auth / API (`AUD-01`, `AUD-03`, `AUD-04`, `AUD-14`) | Non-staff `SiteUser` / anon vs staff on `/api/v1/users/`, CRM/ERP/SOC views, streams, task status & disabled plugins | Privilege escalation blocked; staff-only views & streams reject anon/non-staff (`403`/`302`); disabled plugin APIs return `404` | `pytest tests/test_audit_auth_hardening.py tests/test_rest_api.py tests/tracker/test_security_api_permissions.py tests/test_task_runner.py -v` |
| **S2** | HMAC / SSRF (`AUD-02`, `AUD-08`, `AUD-09`) | Missing secret key, replayed/non-timestamped HMAC, metadata/loopback/redirect SSRF & invalid upload ext | Fail-closed empty secret; timestamped HMAC enforced; SSRF targets & redirects blocked (except `INTELLIGENT_TRACKER_ALLOWED_HOSTS`); unsafe uploads rejected | `pytest tests/tracker/test_ssrf_and_hmac_hardening.py tests/tracker/test_security_events.py tests/test_create_enterprise_site_cli.py -v` |
| **S3** | Task Runner / 12-Factor (`AUD-12`, `AUD-13`) | Hanging/verbose script execution, Windows command execution, unconfigured env vars | No `shell=True`; timeout kills process & closes pipes; bounded log buffer & throttled WS broadcasts; zero hardcoded secret/endpoint fallbacks | `pytest tests/test_task_runner.py tests/test_asgi_runtime_config.py -v` |
| **S4** | Scaffolding Parity (`AUD-05`, `AUD-06`, `AUD-16`) | Generated site settings & standalone `/products/` without `erp`/`cms` | Valid `theme_management.loaders.ThemeTemplateLoader`, correct Celery Beat names, `SECURE_REFERRER_POLICY`, SQLite WAL, guarded imports | `pytest tests/test_create_site.py tests/test_create_site_command.py tests/test_home.py -v` |
| **S5** | ERP / CRM Integrity (`AUD-15`) | Concurrent stock/invoice/sequence writes, multi-step sequence counts & POST `next` redirects | Atomic `StockMovement.save`/`Invoice.save`; `select_for_update(skip_locked=True)` & post-send `SENT`; `distinct=True`; safe redirect validation | `pytest tests/test_crm.py tests/test_erp.py tests/test_timezone_management.py -v` |
| **S6** | Multi-Theme Shim & FR (`AUD-07`, `AUD-10`, `AUD-11`) | `tailwind`/`minimal` modals/dropdowns/collapse, French (`fr`) JS rendering & post-archive `#archiveVaultBtn` | Zero Bootstrap JS needed in `tailwind`/`minimal`; zero FR JS `SyntaxError` (`\|escapejs`); `Re-sync` button remains clickable | `pytest tests/test_theme_management.py tests/test_theme_layout.py tests/test_video_gallery_views.py tests/tracker/ -v` |

## Milestone 1: P0/P1 Auth, Staff-Zone Gating, SSRF, HMAC, Task Runner & 12-Factor Hardening

Child Plan: step_1_auth_ssrf_and_12factor_hardening

- [ ] **rest_api/views.py, rest_api/serializers.py, rest_api/v1_urls.py & plugin_registry/middleware.py**: Block `is_staff`/`is_superuser` privilege escalation, enforce `AppPlugin.requires_staff` in middleware, and gate plugin API routes behind `PluginState`.
- [ ] **crm/views/base.py, erp/views/, intelligent_tracker_hub/views.py, intelligent_tracker_hub/api/ & task_runner/views.py**: Enforce `is_staff` on all Staff-zone views, lock down `LiveStreamProxyApiView`, `LiveTelemetryStreamApiView`, `SecurityStatsApiView`, and `TaskJobStatusAPIView`.
- [ ] **enterprise_website/settings/integrations.py, intelligent_tracker_hub/security.py, api/_ssrf.py & create_enterprise_site/fetcher.py**: Fail closed on unset `INTELLIGENT_TRACKER_SECRET_KEY`, require timestamped HMAC on whitelist/edge ingest, harden upload validation, and block SSRF/redirect hops.
- [ ] **task_runner/tasks.py, enterprise_website/settings/base.py, docker-compose.yml & crm/tasks.py**: Remove Windows `shell=True`, enforce real subprocess timeouts/cleanup & bounded throttled logs, and remove hardcoded secret/endpoint fallbacks & exposed base Flower port.
- [ ] **tests/test_audit_auth_hardening.py & tests/tracker/test_ssrf_and_hmac_hardening.py**: Add branch-complete regression tests covering auth escalation, staff gating, HMAC replay, SSRF redirects, and safe `task_runner` execution.

Verifier: `pytest tests/test_audit_auth_hardening.py tests/tracker/ tests/test_task_runner.py tests/test_rest_api.py tests/test_create_enterprise_site_cli.py tests/test_asgi_runtime_config.py -v`

## Milestone 2: Scaffolding Parity & ERP/CRM Data Integrity

*Deferred to Next Turn / Milestone — create child plan `step_2_scaffolding_and_domain_integrity` after Milestone 1 review gate.*

Scope: Fix `AUD-05` (`settings_renderers.py` `ThemeTemplateLoader` path), `AUD-06` (`home/views.py` `apps.is_installed` guards for `erp`/`cms`), `AUD-16` (scaffolding Celery Beat task names, `SECURE_REFERRER_POLICY`, SQLite WAL/`CONN_MAX_AGE`, `AutoField`, `humanize`, `routable_page`, `i18n`), and `AUD-15` (atomic `StockMovement.save`/`Invoice.save`, `crm/tasks.py` locking & post-send `SENT` status, `SequenceListView` `distinct=True`, and `url_has_allowed_host_and_scheme` validation on `next` POST redirects in `timezone_management`/`crm`).

Verifier: `pytest tests/test_create_site.py tests/test_create_site_command.py tests/test_home.py tests/test_crm.py tests/test_erp.py tests/test_timezone_management.py -v`

## Milestone 3: Tailwind/Minimal Interactive Shim, FR Escapejs, Delegation & Hygiene

*Deferred to Next Turn / Milestone — create child plan `step_3_multitheme_shim_and_hygiene` after Milestone 2 review gate.*

Scope: Implement `AUD-07` (lightweight Vanilla/Alpine compatibility shim + `@layer adapter` CSS for `data-bs-toggle="modal|dropdown|collapse"` & `data-bs-dismiss` in `tailwind` and `minimal` themes without Bootstrap JS), fix `AUD-10` (`|escapejs` on all `{% trans %}` JS literals including `fr` apostrophes), fix `AUD-11` (`#archiveVaultBtn` event delegation & safe DOM updates), clean P2 hygiene/i18n/dead assets (`templates/partials/util.js`, `user_management/templates/user_management/upload_image_form.html`, `crm/analytics.html` `|json_script`, explicit CSRF in `todo/index.html`, untranslated strings in `contact_list.html`/`modules_overview.html`/`_tracker_status_scripts.html`, Nginx `add_header` inheritance, `col-md-9`/mobile drawer/`:aria-expanded` nits), and run a real-browser check across all 3 themes in EN and FR.

Verifier: `pytest tests/test_theme_management.py tests/test_theme_layout.py tests/test_video_gallery_views.py tests/tracker/ -v`
