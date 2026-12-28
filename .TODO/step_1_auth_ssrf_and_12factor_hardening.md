# Step 1: P0/P1 Auth, Staff-Zone Gating, SSRF, HMAC, Task Runner & 12-Factor Hardening

**Parent:** `security_parity_audit_master_roadmap` (Milestone 1)
**Addresses:** `AUD-01`, `AUD-02`, `AUD-03`, `AUD-04`, `AUD-08`, `AUD-09`, `AUD-12`, `AUD-13`, `AUD-14`.
**Pre-Audit Budgets (all target files < 350L):** `rest_api/views.py` (23L), `rest_api/serializers.py` (45L), `rest_api/v1_urls.py` (18L), `plugin_registry/middleware.py` (39L), `crm/views/base.py` (131L), `intelligent_tracker_hub/views.py` (300L), `intelligent_tracker_hub/security.py` (173L), `intelligent_tracker_hub/serializers.py` (292L), `intelligent_tracker_hub/api/whitelist_sync.py` (157L), `intelligent_tracker_hub/api/video_evidence.py` (271L), `intelligent_tracker_hub/api/_telemetry.py` (226L), `task_runner/views.py` (123L; fn `post` 45L -> decompose <= 40L), `task_runner/tasks.py` (172L; fn `run_external_script` 56L -> decompose <= 40L), `enterprise_website/settings/base.py` (181L), `enterprise_website/settings/integrations.py` (133L), `create_enterprise_site/fetcher.py` (255L).

## Scenario Combinations Matrix

| Scenario # | Component | Input / Condition | Expected Behavior | Runnable Check |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | `rest_api` (`AUD-01`) | Non-staff `PATCH /api/v1/users/<own_pk>/` with `is_staff`/`is_superuser`, or `POST` create | Privilege fields ignored/read-only; non-staff `POST` returns `403`; staff retains full management | `pytest tests/test_audit_auth_hardening.py tests/test_rest_api.py -v` |
| **S2** | Staff-Zone Gating (`AUD-03`, `AUD-04`, `AUD-14`) | Non-staff or anonymous request to CRM/ERP/SOC views, camera streams, telemetry, stats, `TaskJobStatusAPIView`, or disabled plugin `/api/v1/` route | Denied (`403`/`302`); disabled plugin API route returns `404` | `pytest tests/test_audit_auth_hardening.py tests/tracker/test_security_api_permissions.py tests/test_task_runner.py -v` |
| **S3** | HMAC Fail-Closed & Replay (`AUD-02`, `AUD-09`) | Unset `INTELLIGENT_TRACKER_SECRET_KEY`, missing `X-Tracker-Timestamp`, empty-body replay on whitelist sync, or unsafe upload extension | Empty secret fails closed (`401`/`403`); missing/stale timestamp rejected; non-staff & disallowed MIME/ext rejected | `pytest tests/tracker/test_ssrf_and_hmac_hardening.py tests/tracker/test_security_events.py -v` |
| **S4** | Outbound SSRF (`AUD-08`) | `127.0.0.1`, RFC1918, `::ffff:169.254.169.254`, metadata host, DNS-resolving private IP, or `302` redirect to internal host | Rejected before connection/redirect; trusted hosts in `INTELLIGENT_TRACKER_ALLOWED_HOSTS` still permitted | `pytest tests/tracker/test_ssrf_and_hmac_hardening.py tests/test_create_enterprise_site_cli.py -v` |
| **S5** | `task_runner/tasks.py` (`AUD-13`) | Non-terminating command exceeding timeout & verbose stdout output | Executed without `shell=True`; killed & pipes closed on timeout; bounded buffer & throttled WS broadcasts | `pytest tests/test_task_runner.py -v` |
| **S6** | 12-Factor Config (`AUD-12`) | Env vars unset vs set in settings, Compose & `secret_keys.py` | Zero hardcoded secret/DB/endpoint fallbacks; Flower port isolated to `docker-compose.override.yml` | `pytest tests/test_asgi_runtime_config.py -v` |

## Milestone 1: Lock Down Privilege Escalation, Staff-Zone Views, Live Streams & Plugin API Gating (`AUD-01`, `AUD-03`, `AUD-04`, `AUD-14`)

- [ ] **rest_api/views.py & rest_api/serializers.py**: Make `is_staff` and `is_superuser` read-only on `UserSerializer` and restrict `POST`/delete/privilege mutations in `UserViewSet` to `IsAdminUser`.
- [ ] **plugin_registry/middleware.py & rest_api/v1_urls.py**: Enforce `AppPlugin.requires_staff` in `PluginGatingMiddleware` for staff-zone routes and gate `intelligent_tracker_hub.api_urls` behind `PluginState` instead of unconditional inclusion.
- [ ] **crm/views/base.py, erp/views/ & intelligent_tracker_hub/views.py**: Replace `LoginRequiredMixin`-only access with explicit `is_staff` enforcement (`UserPassesTestMixin` / shared staff mixin) across CRM, ERP, and Security Hub views.
- [ ] **intelligent_tracker_hub/api/streaming.py, intelligent_tracker_hub/api/security_events.py & task_runner/views.py**: Remove `AllowAny` on `LiveStreamProxyApiView` (also bound `?frames=`), `LiveTelemetryStreamApiView`, and `SecurityStatsApiView`; add staff auth to `TaskJobStatusAPIView` and decompose `post()` to <= 40 lines.
- [ ] **tests/test_audit_auth_hardening.py**: Add tests verifying `UserViewSet` escalation blocking, `is_staff` enforcement across CRM/ERP/SOC/task views, locked-down live stream/stats endpoints, and plugin API gating when disabled.

Verifier: `pytest tests/test_audit_auth_hardening.py tests/test_rest_api.py tests/tracker/test_security_api_permissions.py tests/test_task_runner.py -v`

## Milestone 2: Fail-Closed HMAC, Replay/Upload Hardening & Outbound SSRF Defense (`AUD-02`, `AUD-08`, `AUD-09`)

- [ ] **enterprise_website/settings/integrations.py & intelligent_tracker_hub/security.py**: Remove the hardcoded `INTELLIGENT_TRACKER_SECRET_KEY` fallback so `get_tracker_secret_key()` fails closed to `""`, and require valid `X-Tracker-Timestamp` within skew window (removing raw shared-secret/empty-body HMAC fallbacks).
- [ ] **intelligent_tracker_hub/api/_ssrf.py, intelligent_tracker_hub/api/_telemetry.py, intelligent_tracker_hub/api/streaming.py & intelligent_tracker_hub/api/video_streaming.py**: Extract shared SSRF validator blocking loopback, RFC1918, link-local, metadata, IPv4-mapped IPv6, and DNS-resolved private IPs (with explicit `INTELLIGENT_TRACKER_ALLOWED_HOSTS` opt-in), enforce `allow_redirects=False` on outbound `requests.get`, and route `_stream_remote_edge` / `_download_remote_video` through it.
- [ ] **intelligent_tracker_hub/api/whitelist_sync.py, intelligent_tracker_hub/api/video_evidence.py & intelligent_tracker_hub/serializers.py**: Enforce timestamped HMAC and staff auth (removing dead `request.user.is_authenticated` branches where `authentication_classes = []`), restrict video uploads to staff/HMAC, and validate allowed extensions, MIME types, and file size.
- [ ] **create_enterprise_site/fetcher.py**: Replace post-hoc `response.geturl()` validation with a custom `urllib.request.HTTPRedirectHandler` that validates every redirect hop via `_validate_public_host` before connecting, and validate git clone URLs uniformly.
- [ ] **tests/tracker/test_ssrf_and_hmac_hardening.py & tests/test_create_enterprise_site_cli.py**: Add tests for fail-closed missing secret, timestamped HMAC enforcement & replay rejection, upload extension/MIME filtering, `INTELLIGENT_TRACKER_ALLOWED_HOSTS`, and pre-connect SSRF redirect blocking in both tracker and CLI fetcher.

Verifier: `pytest tests/tracker/test_ssrf_and_hmac_hardening.py tests/tracker/test_security_events.py tests/test_create_enterprise_site_cli.py -v`

## Milestone 3: 12-Factor Hygiene, Safe `task_runner` Subprocess Execution & Step 1 Sign-Off (`AUD-12`, `AUD-13`)

- [ ] **task_runner/tasks.py**: Remove Windows `shell=True`, decompose `run_external_script` (<= 40L) with a watchdog/threaded reader that enforces real timeouts, kills runaway processes and closes pipes in `finally`, caps in-memory `output_lines`, and throttles DB/WebSocket progress broadcasts.
- [ ] **enterprise_website/settings/base.py, enterprise_website/settings/integrations.py, docker-compose.yml, docker-compose.override.yml, crm/tasks.py & custom_tags/management/commands/secret_keys.py**: Remove hardcoded secret/DB/localhost fallbacks (resolving strictly from env vars), move Flower port `5555:5555` binding out of base `docker-compose.yml` into `docker-compose.override.yml`, fix `secret_keys.py` hardcoded `"DB_USER": "root"` and `0600` file permissions, and use `reverse("crm:email_tracking_pixel", ...)` in `crm/tasks.py`.
- [ ] **tests/test_task_runner.py & tests/test_asgi_runtime_config.py**: Add tests verifying timeout termination, pipe cleanup, bounded log buffer, no `shell=True`, and env-driven settings without literal infrastructure/secret fallbacks.
- [ ] **CHANGELOG.md**: Record milestone completion via `diagnose.py changelog add` after running the Step 1 verifier and static budget audit on all modified files.

Verifier: `pytest tests/test_task_runner.py tests/test_asgi_runtime_config.py tests/test_audit_auth_hardening.py tests/tracker/ -v`
