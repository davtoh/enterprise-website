# Phase E5 Implementation Plan: Edge Node (`intelligent_tracker`) Milestone 10 Alignment, Offline `TrackerDB` Sync Engine & VMS SOC Hardening

**Plan Slug:** `intelligent_tracker_phase_e5_alignment`  
**Parent Integration Spec:** `INTELLIGENT_TRACKER_INTEGRATION_PLAN.md` (Phase E5) & `documentation/INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md`  
**Selected Tier:** Tier 2 — Frontier SOTA (Timestamp-Aware HMAC Replay Protection + Edge Telemetry Proxy & Outbox Batch Sync + Pure-SQLite `TrackerDB` Client Engine + VMS HUD & Modal Ergonomics + Full Modularity Paydown)  
**Execution Mode:** 1-Milestone-Per-Turn Execution Gate (`plan_engine.py`)

---

## 1. Executive Summary & 3-Tier Architectural Scope Options

`INTELLIGENT_TRACKER_INTEGRATION_PLAN.md` defines **Phase E5: Edge Node (`intelligent_tracker`) Milestone 10 Alignment & Hardening** as the final integration phase connecting `enterprise_website` (`intelligent_tracker_hub`) with `davtoh/intelligent-tracker`. Furthermore, `diagnose.py audit` identified 8 modularity budget overruns in `intelligent_tracker_hub` (`models.py` at 421L `WARN`, plus 7 functions $> 40$L across `views.py`, `notifications.py`, `api/cameras.py`, `api/streaming.py`, and `api/whitelist_sync.py`) and residual inline `style="..."` attributes in SOC templates.

### 3-Tier Scope Options Evaluated

| Tier | Architectural Scope | Key Capabilities & Deliverables | Trade-Offs & Verdict |
| :--- | :--- | :--- | :--- |
| **Tier 1: Pragmatic Baseline** | Modularity Paydown + Timestamp Header Support + Template Cleanup | Splits `intelligent_tracker_hub/models.py` ($< 350$L) and refactors the 7 functions $> 40$L; accepts optional `X-Tracker-Timestamp` headers on incoming webhooks; removes remaining inline `style="..."` in SOC templates. | **Fastest delivery, low risk:** Brings `intelligent_tracker_hub` to 100% static audit compliance, but leaves `LiveTelemetryStreamApiView` returning synthetic-only tracks, omits an executable reference implementation of the `TrackerDB` SQLite spec, and skips VMS UI modal/HUD upgrades. |
| **Tier 2: Frontier SOTA (Recommended Default)** | Full Phase E5 Contract Alignment + Reference `TrackerDB` Offline Sync Engine + Edge Telemetry Proxy + VMS SOC UI Hardening + Modularity Paydown | 1. **Modularity & HMAC Hardening:** Decomposes `models.py` (421L $\to$ package/submodules $< 250$L) and all 7 oversized functions ($\le 40$L); upgrades `security.py` and `WebhookDispatcher` client helper to support canonical `X-Tracker-Timestamp` + `X-Tracker-Signature` with configurable replay window validation while keeping legacy body-only signatures 100% backwards-compatible.<br>2. **Edge REST Telemetry Bridge & Outbox Flush:** Upgrades `LiveTelemetryStreamApiView` to poll/proxy real edge `GET /api/cameras/<camera_id>/telemetry` (`active_tracks`, `ground_pos`, `velocity`, `zones`, `tripwires`, `recent_alerts`) when `Camera.stream_url` points to a live edge node (with graceful synthetic fallback) and adds idempotent `queue_id` deduplication for offline outbox batch ingestion.<br>3. **Reference `TrackerDB` SQLite Engine & VMS UI Modernization:** Implements a zero-dependency SQLite `TrackerDB` & `EdgeSyncClient` reference module (`intelligent_tracker_hub/edge_sync.py`) implementing `documentation/INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md` (`tracker_sync_state`, `local_whitelist`, `offline_access_queue`, ETag `304` delta-sync, cosine/plate offline auth, outbox flush) tested end-to-end against Hub APIs, plus VMS SOC UI upgrades (in-page camera registration/edit modal, unified live player HUD with tripwire/zone overlays, hash routing, zero inline styles). | **Complete contract verification & zero-regression parity:** Fulfils every bullet in Phase E5 of `INTELLIGENT_TRACKER_INTEGRATION_PLAN.md`, proves the offline SQLite DDL and ETag protocol empirically in automated pytest suites, and eliminates all 8 static modularity warnings. |
| **Tier 3: Novel Moonshot** | Bi-Directional WebSocket / WebRTC Edge Control Plane & Vector Index Push | Replaces HTTP ETag polling and MJPEG proxy streams with persistent bi-directional ASGI WebSockets (`django-channels`), live WebRTC data channels, and binary HNSW vector shard streaming to edge nodes. | **High infrastructure & deployment complexity:** Requires Redis/Daphne ASGI worker topology changes and breaks stateless WSGI compatibility across existing deployments. |

---

## 2. Quantitative Modularity & Target Budgets

All modified and newly created files across all 3 milestones must strictly satisfy the project's Modularity Budgets ($\le 350$ lines soft warning, $\le 500$ lines hard ceiling, $\le 12$ methods/class, $\le 40$ lines/function):

| Target File | Current Lines | Planned Net Lines | Budget Status | Responsibility |
| :--- | ---: | ---: | :--- | :--- |
| `intelligent_tracker_hub/models.py` | 421L (**WARN**) | ~195L ($\le 12$M, $\le 40$L/fn) | **PASS** (< 350L) | Core `Camera` & `SecurityEvent` models; re-exports `SecurityAuditLog` & `VisitorAccessLog` |
| `intelligent_tracker_hub/models_access.py` | 0L (New) | ~185L ($\le 12$M, $\le 40$L/fn) | **PASS** (< 350L) | Extracted `SecurityAuditLog`, `AccessDirection`, `VerificationMethod`, `VisitorAccessLog` |
| `intelligent_tracker_hub/security.py` | 53L | ~125L ($\le 40$L/fn) | **PASS** (< 350L) | HMAC-SHA256 signing/verification, optional `X-Tracker-Timestamp` replay guard & `WebhookDispatcher` |
| `intelligent_tracker_hub/notifications.py` | 92L (84L fn) | ~95L ($\le 40$L/fn) | **PASS** (< 350L) | Decompose `send_visitor_arrival_notification` into recipient, formatter, and dispatch helpers |
| `intelligent_tracker_hub/views.py` | 235L (101L & 44L fn) | ~210L ($\le 40$L/fn) | **PASS** (< 350L) | Decompose `SecurityDashboardView.get_context_data` & `SecurityMockDispatchView.post`; add camera modal handler |
| `intelligent_tracker_hub/api/cameras.py` | 148L (103L fn) | ~150L ($\le 40$L/fn) | **PASS** (< 350L) | Decompose `CameraHeartbeatApiView.post` into auth, upsert, and audit helpers using `_helpers.py` |
| `intelligent_tracker_hub/api/whitelist_sync.py` | 147L (113L fn) | ~155L ($\le 40$L/fn) | **PASS** (< 350L) | Decompose `WhitelistDeltaSyncApiView.get` into auth, queryset filter, ETag digest, and response helpers |
| `intelligent_tracker_hub/api/streaming.py` | 292L (89L & 72L fn) | ~265L ($\le 40$L/fn) | **PASS** (< 350L) | Decompose `generate_synthetic_mjpeg_stream` & `LiveTelemetryStreamApiView.get`; add upstream edge telemetry proxy |
| `intelligent_tracker_hub/edge_sync.py` | 0L (New) | ~240L ($\le 12$M, $\le 40$L/fn) | **PASS** (< 350L) | Reference SQLite `TrackerDB` DDL (`tracker_sync_state`, `local_whitelist`, `offline_access_queue`), offline auth, and ETag/outbox sync client |
| `tests/tracker/test_phase_e5_alignment.py` | 0L (New) | ~260L ($\le 40$L/fn) | **PASS** (< 350L) | Unit & E2E tests for timestamped HMAC, edge telemetry proxy, `TrackerDB` offline sync, and VMS camera modal |

---

## 3. Surface Invariants & Public API Contracts

1. **Backwards-Compatible ORM & Model Import Invariant**:
   - Splitting `intelligent_tracker_hub/models.py` into `models.py` + `models_access.py` must keep `app_label = "intelligent_tracker_hub"` and re-export `Camera`, `CameraStatus`, `SecurityEvent`, `SecurityEventType`, `SecuritySeverity`, `SecurityAuditLog`, `AccessDirection`, `VerificationMethod`, and `VisitorAccessLog` from `intelligent_tracker_hub.models` with **zero new database table renames or migration breaks**.
2. **Backwards-Compatible HMAC-SHA256 & Timestamp Replay Contract**:
   - All existing webhook tests sending `X-Tracker-Signature` over raw `request.body` without `X-Tracker-Timestamp` must continue passing 100%.
   - When `X-Tracker-Timestamp` (ISO-8601 UTC or Unix epoch) is provided alongside `X-Tracker-Signature`, `verify_hmac_signature` validates either the timestamp-bound canonical payload (`f"{timestamp}.".encode() + payload_bytes`) or raw body within the allowed clock-skew window (default 300s), rejecting expired replay timestamps with `401 Unauthorized`.
3. **Edge REST Telemetry Schema & Proxy Fallback Invariant**:
   - `GET /api/v1/security/stream/telemetry/<camera_id>/` must preserve existing response keys (`camera_id`, `camera_name`, `site_id`, `site_name`, `status`, `is_alive`, `fps`, `resolution`, `timestamp`, `active_tracks`, `zones`) and enrich the payload with `tripwires`, `recent_alerts`, and track spatial telemetry (`centroid`, `ground_pos`, `velocity`, `entity_name`, `category`), proxying upstream edge `GET /api/cameras/<camera_id>/telemetry` when configured and falling back to synthetic telemetry when offline.
4. **Offline SQLite `TrackerDB` Spec Parity**:
   - `intelligent_tracker_hub/edge_sync.py` must implement the exact 3 tables (`tracker_sync_state`, `local_whitelist`, `offline_access_queue`) and indexes defined in `documentation/INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md`, using `tempfile.TemporaryDirectory()` in all tests (never creating persistent `data/tracker_db.sqlite3` files in the workspace).
5. **SOC Dashboard DOM & Bootstrap 5.3 Clean Style Invariant**:
   - All existing DOM IDs (`siteFilterForm`, `btnAudioChime`, `videoMatrixContainer`, `tile-{{ cam.camera_id }}`, `stream-img-{{ cam.camera_id }}`, `canvas-overlay-{{ cam.camera_id }}`, `fps-badge-{{ cam.camera_id }}`, `occupancy-badge-{{ cam.camera_id }}`) must remain intact while removing ad-hoc inline `style="..."` attributes in favor of semantic CSS classes and Bootstrap utilities.

---

## 4. Scenario Combinations Matrix

| Scenario ID | Milestone | Subsystem Under Test | Verification Command | Expected Outcome |
| :--- | :--- | :--- | :--- | :--- |
| **SC-E501** | Milestone 1 | Modularity Paydown (`models.py`, `views.py`, `notifications.py`, `api/cameras.py`, `api/whitelist_sync.py`) & Timestamped HMAC `WebhookDispatcher` | `pytest tests/test_intelligent_tracker_hub.py tests/tracker/` | 100% pass; `diagnose.py audit --path intelligent_tracker_hub` passes on refactored modules; valid & replay-expired `X-Tracker-Timestamp` verified |
| **SC-E502** | Milestone 2 | Edge REST Telemetry Bridge (`/api/cameras/<id>/telemetry` $\to$ Hub `/api/v1/security/stream/telemetry/<id>/`) & Idempotent Outbox Queue Ingestion | `pytest tests/tracker/test_cameras.py tests/tracker/test_phase_e5_alignment.py -k telemetry` | 100% pass; upstream edge telemetry JSON maps `active_tracks`, `zones`, `tripwires`, `recent_alerts`; unreachable edge falls back to synthetic loop |
| **SC-E503** | Milestone 3 | Reference `TrackerDB` Offline SQLite Cache (`tracker_sync_state`, `local_whitelist`, `offline_access_queue`), ETag `304` Sync & Outbox Flush | `pytest tests/tracker/test_phase_e5_alignment.py -k tracker_db` | 100% pass; initial sync populates `local_whitelist`; second sync receives `304`; offline ANPR/cosine decisions queue in `offline_access_queue` and flush to `/api/v1/security/access/` |
| **SC-E504** | Milestone 3 | VMS SOC Dashboard Ergonomics (In-Page Camera Modal, Unified HUD, Hash Routing, Zero Inline Styles) & Full Suite | `pytest` | 100% repository-wide pass; `diagnose.py audit --path intelligent_tracker_hub` exits `0` with zero budget overruns |

---

## 5. Multi-Phase Roadmap & Milestones

### Milestone 1: Modularity Budget Paydown (`models.py`, `views.py`, `notifications.py`, `api/*.py`) & Timestamp-Aware HMAC `WebhookDispatcher` (**ACTIVE EXECUTION TARGET**)
- [ ] **intelligent_tracker_hub/models.py & intelligent_tracker_hub/models_access.py**: Extract `SecurityAuditLog`, `AccessDirection`, `VerificationMethod`, and `VisitorAccessLog` into `intelligent_tracker_hub/models_access.py` (with `Meta.app_label = "intelligent_tracker_hub"`) and re-export them in `intelligent_tracker_hub/models.py` so `models.py` drops from 421L to $< 220$L with zero migration side effects.
- [ ] **intelligent_tracker_hub/notifications.py, intelligent_tracker_hub/views.py, intelligent_tracker_hub/api/cameras.py & intelligent_tracker_hub/api/whitelist_sync.py**: Decompose `send_visitor_arrival_notification` (84L), `SecurityDashboardView.get_context_data` (101L), `SecurityMockDispatchView.post` (44L), `CameraHeartbeatApiView.post` (103L), and `WhitelistDeltaSyncApiView.get` (113L) into focused helper functions ($\le 40$L each) and prune unused imports flagged by `arch-map`.
- [ ] **intelligent_tracker_hub/security.py & intelligent_tracker_hub/api/_helpers.py**: Add `X-Tracker-Timestamp` ISO-8601/epoch signature support and configurable replay-window validation (`verify_timestamped_hmac`) plus an edge-compatible `WebhookDispatcher` signing helper class while preserving 100% backwards compatibility for body-only `X-Tracker-Signature` requests.
- [ ] **tests/tracker/test_phase_e5_alignment.py**: Add unit and webhook integration tests for `WebhookDispatcher` signing, timestamp-bound HMAC verification, replay-window rejection (`401`), and model re-export parity.
- [ ] **CHANGELOG.md**: Record Milestone 1 completion via `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" changelog add`.

### Milestone 2: Edge REST Telemetry Bridge (`GET /api/cameras/<camera_id>/telemetry`), `streaming.py` Modularity Paydown & Idempotent Outbox Queue Support (*Deferred to Next Turn / Milestone*)
- [ ] **intelligent_tracker_hub/api/streaming.py**: Decompose `generate_synthetic_mjpeg_stream` (89L) and `LiveTelemetryStreamApiView.get` (72L) into modular helpers ($\le 40$L each); add `_fetch_edge_camera_telemetry(camera)` to poll upstream edge `GET /api/cameras/<camera_id>/telemetry` (normalizing `active_tracks` with `centroid`, `ground_pos`, `velocity`, `entity_name`, `category`, `zones`, `tripwires`, and `recent_alerts`) with automatic fallback to synthetic telemetry when offline or `mock://`.
- [ ] **intelligent_tracker_hub/api/access_control.py & intelligent_tracker_hub/serializers.py**: Add optional `queue_id` (UUID/string) support to `SecurityAccessIngestSerializer` and `SecurityAccessIngestApiView` so edge nodes flushing `offline_access_queue` rows achieve idempotent deduplication without creating duplicate `VisitorAccessLog` records on network retry.
- [ ] **tests/tracker/test_phase_e5_alignment.py**: Add tests verifying upstream edge REST telemetry proxy mapping, synthetic fallback when edge telemetry times out, and idempotent `queue_id` outbox flush on `POST /api/v1/security/access/`.
- [ ] **CHANGELOG.md**: Record Milestone 2 completion via `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" changelog add`.

### Milestone 3: Reference Offline SQLite `TrackerDB` Sync Engine (`edge_sync.py`), VMS SOC Dashboard Ergonomics & Phase E5 Sign-Off (*Deferred to Next Turn / Milestone*)
- [ ] **intelligent_tracker_hub/edge_sync.py**: Implement the self-contained SQLite `TrackerDB` and `EdgeSyncClient` reference implementation conforming to `documentation/INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md` (`tracker_sync_state`, `local_whitelist`, `offline_access_queue` DDL, ETag `If-None-Match` delta-sync with `304 Not Modified`, offline ANPR plate + 512-d cosine similarity authorization, and transactional outbox flush).
- [ ] **intelligent_tracker_hub/urls.py, intelligent_tracker_hub/views.py & intelligent_tracker_hub/templates/intelligent_tracker_hub/**: Upgrade VMS SOC dashboard ergonomics with an in-page modal form for registering/configuring edge cameras (`CameraUpsertView`), unified live player HUD overlays (rendering `tripwires`, `zones`, and track ground-plane coordinates on the telemetry canvas), hash-based tab/camera routing, and full removal of inline `style="..."` attributes in SOC templates and `admin.py`.
- [ ] **INTELLIGENT_TRACKER_INTEGRATION_PLAN.md & tests/tracker/test_phase_e5_alignment.py**: Add end-to-end `TrackerDB` offline sync/auth/flush tests (using isolated `tmp_path` SQLite DBs) and VMS camera modal/HUD tests; mark Phase E5 *(Completed)* in `INTELLIGENT_TRACKER_INTEGRATION_PLAN.md`; verify `diagnose.py audit --path intelligent_tracker_hub` passes with 0 defects.
- [ ] **CHANGELOG.md**: Record Milestone 3 completion via `python "<config_dir>/skills/system-diagnostics/scripts/diagnose.py" changelog add`.
