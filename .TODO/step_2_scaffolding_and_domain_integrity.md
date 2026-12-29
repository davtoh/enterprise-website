# Step 2: Scaffolding Parity, Optional-App Guards & ERP/CRM Data Integrity

**Parent:** `security_parity_audit_master_roadmap` (Milestone 2)
**Addresses:** `AUD-05`, `AUD-06`, `AUD-15`, `AUD-16`.
**Pre-Audit Budgets (all target files < 350L):** `plugin_registry/scaffolding/settings_renderers.py` (305L; fns <= 35L), `home/views.py` (99L), `erp/models/catalog.py` (195L), `erp/models/invoicing.py` (212L), `crm/tasks.py` (209L; `_send_broadcast_to_contact` 39L -> keep <= 40L), `crm/views/sequences.py`, `crm/views/leads.py`, `timezone_management/views.py`.

## Scenario Combinations Matrix

| Scenario # | Component | Input / Condition | Expected Behavior | Runnable Check |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | Scaffolding Loader & Apps (`AUD-05`, `AUD-16`) | Generated project settings rendered by `plugin_registry/scaffolding/settings_renderers.py` | Uses `theme_management.loaders.ThemeTemplateLoader`, `DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'`, includes `django.contrib.humanize`, `wagtail.contrib.routable_page`, and `django.template.context_processors.i18n`, plus `ROSETTA_*` defaults | `pytest tests/test_create_site.py tests/test_create_site_command.py -v` |
| **S2** | Scaffolding Security, DB & Celery (`AUD-16`) | Generated settings for SQLite vs Postgres, security, and Celery Beat | SQLite sets `timeout=20` & WAL `init_command`; non-SQLite sets `CONN_MAX_AGE`; `SECURE_REFERRER_POLICY` defaults to `strict-origin-when-cross-origin` with `X_FRAME_OPTIONS = 'DENY'` & HSTS `DEBUG`/`else` parity; Beat uses `crm.process_email_sequences` & `erp.check_low_stock_alerts` | `pytest tests/test_create_site.py tests/test_create_site_command.py -v` |
| **S3** | Optional-App Guards (`AUD-06`) | `ProductsView` / `_get_seeded_cms_page` when `erp` or `cms` is not installed | Gracefully returns `cms_page = None` and `products = []` without `ImportError` / `ModuleNotFoundError` | `pytest tests/test_home.py -v` |
| **S4** | ERP Atomic Writes (`AUD-15`) | `StockMovement.save()` failing during product lock/update & concurrent `Invoice.save()` number generation | `StockMovement` row rolls back atomically with product update failure; `Invoice.save()` allocates unique invoice numbers inside `transaction.atomic()` with retry on `IntegrityError` | `pytest tests/test_erp.py -v` |
| **S5** | CRM Sequence Locking & Post-Send Logging (`AUD-15`) | Concurrent `process_email_sequences`, failing `send_mail`, & multi-step `SequenceListView` | Due enrollments locked via `select_for_update(skip_locked=True)` per enrollment inside `transaction.atomic()`; `EmailDeliveryLog` created post-send (`SENT` only after `send_mail` succeeds, `FAILED` on exception, reusing pre-generated `tracking_token`); `SequenceListView` uses `distinct=True` | `pytest tests/test_crm.py -v` |
| **S6** | Safe POST `next` Redirects (`AUD-15`) | `POST` with external/scheme-relative `next` URL (`https://evil.example`, `//evil.example`) to `timezone_management` / `crm` | Rejected via `url_has_allowed_host_and_scheme(..., allowed_hosts={request.get_host()})` and falls back to safe default route | `pytest tests/test_timezone_management.py tests/test_crm.py -v` |

## Milestone 1: Scaffolding Parity & Optional-App Guards (`AUD-05`, `AUD-06`, `AUD-16`)

- [x] **plugin_registry/scaffolding/settings_renderers.py**: Fix `ThemeTemplateLoader` path to `theme_management.loaders.ThemeTemplateLoader`; add `django.contrib.humanize`, `wagtail.contrib.routable_page`, `django.template.context_processors.i18n`, `ROSETTA_*` settings, and `DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'`; add SQLite WAL/timeout `OPTIONS` and non-SQLite `CONN_MAX_AGE`; add `SECURE_REFERRER_POLICY` (`strict-origin-when-cross-origin`), `X_FRAME_OPTIONS` (`DENY`), and HSTS parity; fix Celery Beat task names to `crm.process_email_sequences` and `erp.check_low_stock_alerts`; keep file under 350 lines (split helper if needed) and every function <= 40 lines.
- [x] **home/views.py**: Guard `_get_seeded_cms_page` with `apps.is_installed("cms")` + `ImportError` fallback and guard `ProductsView.get_context_data` with `apps.is_installed("erp")` + `ImportError` fallback (matching `home/services.py` convention).
- [x] **tests/test_create_site.py, tests/test_create_site_command.py & tests/test_home.py**: Add assertions verifying rendered scaffolding settings (`ThemeTemplateLoader`, Celery Beat task names, `SECURE_REFERRER_POLICY`, SQLite WAL/`CONN_MAX_AGE`, `DEFAULT_AUTO_FIELD`, `humanize`, `routable_page`, `i18n` context processor) and mocked uninstalled `cms`/`erp` behavior on `home` views.

Verifier: `pytest tests/test_create_site.py tests/test_create_site_command.py tests/test_home.py -v`

## Milestone 2: ERP/CRM Data Integrity, Sequence Locking, Post-Send Logging & Safe Redirects (`AUD-15`)

*Deferred to Next Turn / Milestone — execute after Milestone 1 verification and review gate.*

- [x] **erp/models/catalog.py & erp/models/invoicing.py**: Wrap `StockMovement.save()` (`super().save` + `Product` `select_for_update` stock update) in a single `transaction.atomic()` block; wrap `Invoice.save()` number allocation + `super().save` in `transaction.atomic()` with bounded retry on `IntegrityError` when auto-generating `invoice_number`.
- [x] **crm/tasks.py**: Claim and process each due enrollment inside `transaction.atomic()` using `select_for_update(skip_locked=True)`; pre-generate `tracking_token = uuid.uuid4()` before `send_mail()` and create `EmailDeliveryLog` post-send (`SENT` only after `send_mail` succeeds, `FAILED` on exception) in both `_dispatch_sequence_step_email` and `_send_broadcast_to_contact`; keep all functions <= 40 lines.
- [x] **crm/views/sequences.py, crm/views/leads.py & timezone_management/views.py**: Add `distinct=True` to `Count("steps", distinct=True)` and `Count("enrollments", distinct=True)` in `SequenceListView.get_queryset()`; validate POST `next` redirects via `url_has_allowed_host_and_scheme(url=next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure())` (matching `theme_management/views.py` pattern) in `timezone_management/views.py`, `LeadStageUpdateView.post`, and `ProcessSequencesNowView.post`.
- [x] **tests/test_erp.py, tests/test_crm.py & tests/test_timezone_management.py**: Add regression tests for atomic `StockMovement.save` rollback, `Invoice.save` collision retry, `process_email_sequences` locking query & post-send `SENT`/`FAILED` logging (without pre-send `SENT` record), `SequenceListView` distinct counts, and malicious `next` redirect rejection across all 3 views.
- [x] **CHANGELOG.md**: Record Step 2 completion via `diagnose.py changelog add` after running the verifier and static budget audit on all modified files.

Verifier: `pytest tests/test_erp.py tests/test_crm.py tests/test_timezone_management.py -v`
