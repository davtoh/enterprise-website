# Backlog: Regress-Audit Cleanup (Test Budgets, Scaffolding Defaults & Docs Sync)

**Branch:** `feature/major-architecture-vulnerability-improvements` (`HEAD 67bdc3d6` vs `merge-base:main 52219213`)  
**Source:** `/frontier-architect regress-audit` (read-only audit; 524/524 tests pass on HEAD vs 381/381 on base)  
**Note on `RA-WEAKENED-TESTS-030ae9`:** `tests/test_webprogram.py::test_webprogram_index2_view` was verified as an intentional removal alongside unrouted dead view `webprogram.views.index2` in Step 1 Milestone 2 (`webprogram/urls.py` at base only routed `views.index`), and requires no remediation.

---

## Scenario Combinations Matrix

| Scenario ID | Scope | Verification Command | Expected Outcome |
| :--- | :--- | :--- | :--- |
| **SC-RA01** | Test modularity & full regression parity | `python -m pytest -q` | All tests pass with zero removed assertions or new failures (baseline: 524 passed) |
| **SC-RA02** | Scaffolding zero-hardcoded-defaults compliance | `python -m pytest tests/test_create_site.py tests/test_create_site_command.py tests/test_create_enterprise_site_cli.py` | 100% pass; generated projects pass `manage.py check` and `manage.py migrate` without hardcoded host/port fallbacks |
| **SC-RA03** | Static modularity audit | `DJANGO_SETTINGS_MODULE=enterprise_website.settings python <config_dir>/skills/system-diagnostics/scripts/diagnose.py audit --only smells --path tests/test_cms.py tests/test_plugin_registry.py tests/test_video_gallery.py tests/erp/test_invoices_and_pdf.py tests/erp/test_products_and_inventory.py plugin_registry/scaffolding/settings_renderers.py` | All audited files `<= 350L` and all functions `<= 40L` |

---

## Cleanup Checklist

- [x] **tests/test_cms.py**: Split 443L file into focused test modules <= 350L (`tests/test_cms.py` 274L, `tests/test_cms_blocks.py` 182L) and refactored the 3 long theme tests to <= 40L each via shared helpers without reducing assertions.
- [x] **tests/test_plugin_registry.py**: Split 443L file into focused test modules <= 350L (`tests/test_plugin_registry.py` 249L, `tests/test_plugin_marketplace.py` 205L).
- [x] **tests/test_video_gallery.py**: Split 443L file into focused test modules <= 350L (`tests/test_video_gallery.py` 193L, `tests/test_video_gallery_views.py` 211L) and refactored `test_public_vs_staff_isolation` into 3 focused tests + `_make_video` helper (all <= 40L).
- [x] **tests/erp/test_invoices_and_pdf.py & tests/erp/test_products_and_inventory.py**: Refactored `test_invoice_crm_backfill_on_save_and_form` (222L file) and `test_product_public_catalog_filtering_and_form` (225L file) into focused tests <= 40L each via shared helpers.
- [x] **plugin_registry/scaffolding/settings_renderers.py**: Replaced hardcoded fallback literals (`'localhost,127.0.0.1'`, `'http://localhost:8000'`, DB ports `'3306'`/`'5432'`) with pure `os.getenv(..., '')` lookups (dev values kept in `.env.example` via `plugin_registry/scaffolding/renderers.py`), verified by 56/56 scaffolding tests (`manage.py check` + `manage.py migrate` pass).
- [x] **AGENTS.md & docs/ARCHITECTURE.md**: Fixed stale symbol references in `AGENTS.md` (`get_active_plugins()` -> `get_enabled_plugins()`/`_get_plugin_states()`, `SiteConfiguration` -> `PluginState`, `CRM service modules` -> `home/services.py`) and updated `docs/ARCHITECTURE.md` Sections 1-2 to reflect the landed Phases 1-5 state (19 internal apps, authenticated `UserViewSet`, cleaned `scripts.html`/`user_management`/`webprogram`/`dashboard.html`, `ContactView` CRM ingestion, `timezone_management` namespace, `528 passed`).

## Milestone 1: Work through the backlog

- [x] **.TODO/regress_audit_cleanup.md**: Land every backlog item above and record evidence.

Verifier: `python -m pytest -q`

## Follow-Up Findings (`step_1_auth_ssrf_and_12factor_hardening` M2)

- [x] **tests/test_create_enterprise_site_cli.py** (`RA-CROSSED-350-b99734`): Split `TestTemplateFetcher` and its helpers into `tests/test_create_enterprise_site_fetcher.py` (207L); `tests/test_create_enterprise_site_cli.py` is now 156L (`<= 350L`, all functions `<= 40L`).
- [x] **tests/tracker/test_tracker_config_and_ux.py** (`RA-NEW-LONG-FUNCTION-be9b0d`): Extracted `_mock_telemetry_resp()` helper and trimmed `test_live_telemetry_fallback_reason_reporting()` from 41L to `<= 40L` (file: 214L, all functions `<= 40L`).
- [x] **tests/tracker/test_video_evidence.py** (`RA-CROSSED-350-b126ba`): Extracted archive, corruption fallback, and forced repair tests into `tests/tracker/test_video_evidence_archive.py` and updated `tests/test_intelligent_tracker_hub.py` re-exports (`tests/tracker/test_video_evidence.py` is now 236L `<= 350L`; new file has all functions `<= 40L`).
