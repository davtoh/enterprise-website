# Retro 16-Session Follow-Ups Backlog (2026-12-20)

Compiled from `retro_16sess_1220` local telemetry (`.frontier/LEARN_QUEUE.md`, `diagnose.py scan`, `diagnose.py traces`, `plan_engine.py plans`) so all pending project items are Git-tracked and survive switching machines.

- **Upstream tooling note:** `DEFECT-001` (`MIXED_CLOCK_DOMAIN` in `enterprise_website/diagnostic_perf.py:51`) is a confirmed tooling false positive tracked in `skills/.TODO/retro_16sess_1220_tooling_backlog.md` (Milestone 3) and is excluded from code fixes here.
- **Unpushed branch note:** Confirm branch commits are pushed to remote before switching computers.

## Milestone 1: Invoice Email Signature Triage & Diagnostics Rules Promotion

*Active Execution Target.*

- [x] **erp/views/invoices.py**: triage `DEFECT-002` (`CALLABLE_SIGNATURE_DRIFT`, HIGH) at `InvoiceSendEmailView.post` (line 166) comparing `send_invoice_email` Celery task definition against synchronous fallback `send_invoice_email(invoice.pk)`; fix argument mismatch or add a regression test and dismiss with rationale if confirmed false positive on a bound Celery task.
- [x] **AGENTS.md**: promote the pending `.frontier/LEARN_QUEUE.md` lesson — keep `DiagnosticsSafeRedirectMiddleware` ahead of Wagtail `RedirectMiddleware` lookups and avoid `LOGGING["disable_existing_loggers"] = True` so one-time missing-engine warnings and `caplog` propagate cleanly.
- [x] **tests/test_diagnostics_connector.py** and **tests/test_diagnostics_hud_middleware.py**: re-run connector/HUD tests plus `diagnose.py scan` (confirm `DEFECT-001` clears once upstream `skills/` Milestone 3 lands) and record `plan_engine.py retrospective`.

Verifier: `python -m pytest tests/test_diagnostics_connector.py tests/test_diagnostics_hud_middleware.py -v` *(run via repo `.venv` Python: `.venv/bin/python` on macOS/Linux or `.venv\Scripts\python.exe` on Windows)*

## Scenario Combinations Matrix

| Scenario | Trigger / Input | Expected Behavior | Verifier |
| :--- | :--- | :--- | :--- |
| Celery broker unavailable sync fallback | `InvoiceSendEmailView.post` catches broker failure and calls `send_invoice_email(invoice.pk)` | Argument signature matches task definition (or documented bound-task dismissal rationale) | `diagnose.py scan` + invoice view test |
| Wagtail redirect ordering on diagnostics routes | Request to `/api/diagnostics/*` with unmigrated or empty DB | `DiagnosticsSafeRedirectMiddleware` prevents Wagtail `RedirectMiddleware` 500s | `tests/test_diagnostics_connector.py` |
| Missing-engine warning & `caplog` capture | `LOGGING` configured without `disable_existing_loggers: True` | One-time missing-engine warning propagates cleanly to logs and `caplog` | `tests/test_diagnostics_hud_middleware.py` |
