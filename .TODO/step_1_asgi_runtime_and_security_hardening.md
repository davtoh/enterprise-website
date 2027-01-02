# Step 1: ASGI Async Streaming, Security Hub Auth & Runtime Hardening

**Parent:** `audit_remediation_master_roadmap` (Milestone 1)
**Addresses:** `OBS-009`, anonymous Security Hub API/WebSocket exposure, ASGI/WebSocket entrypoint mismatch, SQLite locking, and silent `django.request` ERROR logging.
**Pre-Audit Budgets (all target files `< 350L`):** `streaming.py` (205L), `video_streaming.py` (245L), `cameras.py` (147L), `access_control.py` (288L), `security_events.py` (228L), `asgi.py` (24L), `routing.py` (13L), `storage.py` (62L), `consumers.py` (61L).

## Scenario Combinations Matrix

| Scenario # | Component | Input / Condition | Expected Behavior | Runnable Check |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | `streaming.py` | Async iteration of MJPEG `StreamingHttpResponse.__aiter__()` | Yields frames incrementally without `sync_to_async(list)` materialization; cancels cleanly; closes upstream HTTP stream | `pytest tests/tracker/test_streaming_async.py -v` |
| **S2** | `video_streaming.py` | File range stream, invalid `Range` header, oversized remote download | Streams async chunks; returns `416` when `start > end` or `start >= file_size`; rejects remote payload exceeding cap | `pytest tests/tracker/test_streaming_async.py -v` |
| **S3** | `intelligent_tracker_hub/api/` | Anonymous, non-staff, staff, and HMAC-signed edge requests | Anonymous/non-staff get `403` on ViewSets & archive; staff get `200`; valid HMAC edge ingest still passes | `pytest tests/tracker/test_security_api_permissions.py tests/tracker/test_security_events.py -v` |
| **S4** | `task_runner/consumers.py` | Unauthenticated vs authenticated staff WebSocket connect | Unauthenticated/non-staff rejected prior to `accept()`; staff accepted | `pytest tests/test_task_runner.py -v` |
| **S5** | `asgi.py` / `storage.py` / `integrations.py` | Import `enterprise_website.asgi:application`, SQLite settings, logging | Both `http` and `websocket` scopes registered; SQLite timeout/WAL & Postgres `CONN_MAX_AGE` configured; `django.request` logs to console | `pytest tests/test_asgi_runtime_config.py -v` |

## Milestone 1: Async Streaming Generators & Bounded Video Downloads (OBS-009)

- [x] **intelligent_tracker_hub/api/streaming.py**: Convert generate_synthetic_mjpeg_stream and stream_mjpeg_gateway to async generators with asyncio.sleep, disconnect-safe cancellation, and context-managed streaming HTTP clients; close responses cleanly in LiveTelemetryStreamApiView.
- [x] **intelligent_tracker_hub/api/video_streaming.py**: Convert _file_range_iterator, _full_file_iterator, and edge_stream_generator to async generators; return 416 Range Not Satisfiable on invalid Range headers; enforce max-size cap and context-managed streaming in _download_remote_video.
- [x] **tests/tracker/test_streaming_async.py**: Add ASGI async-iteration tests proving StreamingHttpResponse.__aiter__ yields incrementally without list() materialization, handles cancellation cleanly, rejects invalid Range with 416, and enforces download size caps.

Verifier: `pytest tests/tracker/test_streaming_async.py -v`

## Milestone 2: Lock Down Security Hub DRF ViewSets & Task Runner WebSockets

- [x] **intelligent_tracker_hub/api/cameras.py**: Require authenticated staff permissions on CameraViewSet while preserving HMAC-authenticated edge heartbeat ingest.
- [x] **intelligent_tracker_hub/api/access_control.py**: Require authenticated staff permissions on VisitorAccessLogViewSet while preserving HMAC-authenticated edge access ingest.
- [x] **intelligent_tracker_hub/api/security_events.py**: Set explicit IsAuthenticated + IsAdminUser permissions on SecurityEventViewSet and SecurityAuditLogViewSet to prevent anonymous read inheritance.
- [x] **intelligent_tracker_hub/api/video_streaming.py**: Replace AllowAny on VideoEvidenceArchiveApiView with authenticated staff permissions and verify staff/public visibility enforcement on VideoEvidenceStreamGatewayApiView.
- [x] **task_runner/consumers.py**: Reject unauthenticated or non-staff WebSocket connections in connect() before accept().
- [x] **tests/tracker/test_security_api_permissions.py**: Verify 403 for anonymous/non-staff and 200 for staff across all Security Hub API ViewSets plus WebSocket auth rejection in task_runner.

Verifier: `pytest tests/tracker/test_security_api_permissions.py tests/tracker/test_security_events.py tests/test_task_runner.py -v`

## Milestone 3: Unify ASGI WebSocket Entrypoint, SQLite WAL/Timeout, Error Logging & OBS-009 Closure

- [x] **enterprise_website/asgi.py**: Mount AuthMiddlewareStack(URLRouter(task_runner.routing.websocket_urlpatterns)) under "websocket" in ProtocolTypeRouter to match enterprise_website/routing.py and Dockerfile CMD.
- [x] **enterprise_website/settings/storage.py**: Add SQLite busy timeout (20s) + WAL mode connection setup and env-configurable Postgres CONN_MAX_AGE.
- [x] **enterprise_website/settings/integrations.py**: Add console handler to django.request ERROR logging so Daphne 500 tracebacks are never silently dropped.
- [x] **tests/test_asgi_runtime_config.py**: Add tests verifying enterprise_website.asgi:application handles http + websocket scopes, SQLite timeout/WAL configuration, and django.request console logging.
- [x] **CHANGELOG.md**: Record milestone completion via 'python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" changelog add' and resolve OBS-009 via 'diagnose.py observations resolve --id OBS-009 --resolution "..." --commit <sha>' after full regression verification.

Verifier: `pytest tests/test_asgi_runtime_config.py tests/tracker/ tests/test_task_runner.py -v`
