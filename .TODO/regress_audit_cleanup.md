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

- [ ] **tests/test_cms.py**: Split 443L file into focused test modules <= 350L (e.g. core pages/i18n vs StreamField block rendering) and refactor `test_standard_page_renders_streamfield_across_themes` (58L), `test_standard_page_renders_video_gallery_and_poll_blocks_across_themes` (72L), and `test_standard_page_renders_product_showcase_block_across_themes` (58L) to <= 40L each without reducing assertions.
- [ ] **tests/test_plugin_registry.py**: Split 443L file into focused test modules <= 350L (e.g. registry/gating vs marketplace admin views & menu caching).
- [ ] **tests/test_video_gallery.py**: Split 443L file into focused test modules <= 350L and refactor `test_public_vs_staff_isolation` (83L) into focused tests/helpers <= 40L each.
- [ ] **tests/erp/test_invoices_and_pdf.py & tests/erp/test_products_and_inventory.py**: Refactor `test_invoice_crm_backfill_on_save_and_form` (48L) and `test_product_public_catalog_filtering_and_form` (47L) to <= 40L each via shared fixtures/helpers.
- [ ] **plugin_registry/scaffolding/settings_renderers.py**: Replace hardcoded fallback literals (`'localhost,127.0.0.1'`, `'http://localhost:8000'`, DB ports `'3306'`/`'5432'`) at lines 127, 169, and 190 with pure `os.getenv(...)` lookups using safe empty-string defaults (keeping dev values in `.env.example`), and verify generated projects still pass `manage.py check` and `manage.py migrate`.
- [ ] **AGENTS.md & docs/ARCHITECTURE.md**: Fix stale symbol references in `AGENTS.md` (`get_active_plugins()` -> `get_enabled_plugins()`/`_get_plugin_states()`, `SiteConfiguration` -> `PluginState`, `CRM service modules` -> `home/services.py`) and update `docs/ARCHITECTURE.md` Sections 1-2 to reflect the landed Phases 1-5 state (19 internal apps, authenticated `UserViewSet`, cleaned `scripts.html`/`user_management`/`webprogram`/`dashboard.html`, `ContactView` CRM ingestion, and `timezone_management` namespace).

## Milestone 1: Work through the backlog

- [ ] **.TODO/regress_audit_cleanup.md**: Land every backlog item above and record evidence.

Verifier: `python -m pytest -q`
