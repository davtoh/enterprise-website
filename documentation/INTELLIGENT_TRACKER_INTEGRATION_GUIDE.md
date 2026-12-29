# Enterprise Hub & Intelligent Tracker Integration Guide
## Connecting Edge AI Vision Nodes (`intelligent-tracker`) to the Enterprise Cloud Hub (`enterprise-website`)

---

### 1. Executive Architecture & System Topology

The **Enterprise Website** functions as the central **Security Operations Center (SOC) Cloud Hub** for distributed, on-premise **Intelligent Tracker** edge nodes. This architecture separates high-frequency, GPU/NPU-accelerated video inference on edge nodes from central identity governance, multi-site video archiving, compliance holds, and bilingual communication on the Hub.

```mermaid
flowchart TD
    subgraph EdgeTier [Edge Tier: On-Premise LAN Camera Subnet]
        Cam[IP / CCTV Cameras] --> Inference[YOLOv8/11 + OSNet + SORT]
        Inference --> LocalVMS[FastAPI Edge Daemon: /stream & /telemetry]
        LocalDB[(Offline SQLite TrackerDB)] <--> Inference
    end

    subgraph HubTier [Enterprise Cloud Hub: Central Web Platform]
        SOC[SOC Operations Dashboard: /security/]
        ProxyGateway[Live Stream Reverse Proxy Gateway]
        EventsWebhook[Security Event Webhook Ingest]
        Vault[Video Evidence Vault & Range Proxy]
        CRMSync[CRM Access Control & Whitelist Engine]
        Notify[Bilingual Notification Engine: EN/ES]
    end

    LocalVMS -->|Authenticated Live MJPEG Stream| ProxyGateway
    LocalVMS -->|Real-time Bounding Box Telemetry| ProxyGateway
    Inference -->|Signed Security Alerts: HMAC-SHA256| EventsWebhook
    Inference -->|Zero-Copy Metadata Registration| Vault
    CRMSync -->|ETag Delta-Sync Whitelist & Biometrics| LocalDB
    Inference -->|Gate Access Event Ingestion| CRMSync
    CRMSync -->|Host Arrival Alerts| Notify
    ProxyGateway --> SOC
    EventsWebhook --> SOC
```

---

### 2. Hub-Side Configuration & Security Architecture

#### A. Shared Cryptographic Secret (Canonical Timestamped HMAC-SHA256)
All edge-to-hub communications that alter security state or fetch site credentials (`POST /api/v1/security/events/`, `POST /api/v1/security/access/`, and `GET /api/v1/security/whitelist/`) require **canonical timestamped HMAC-SHA256** authentication using **both** HTTP headers:
- `X-Tracker-Timestamp`: ISO-8601 UTC/offset timestamp or Unix epoch seconds (must fall within `INTELLIGENT_TRACKER_TIMESTAMP_TOLERANCE`, default `300` seconds).
- `X-Tracker-Signature`: `sha256=<hex>` (or raw `<hex>`) digest computed over `f"{timestamp}." + payload_bytes`.

Configure the shared secret, optional global edge node base URL, LAN SSRF allowlist, and archive cap in the Hub's `.env` configuration:
```env
# Optional global base URL for Edge AI Vision Node (leave empty for simulated/per-camera URLs)
INTELLIGENT_TRACKER_BASE_URL=
# Shared secret for Edge AI Vision Node verification (fails closed to "" if unset)
INTELLIGENT_TRACKER_SECRET_KEY="replace-with-a-cryptographically-secure-random-token"
# Optional comma-separated allowlist of trusted private/LAN hosts, host:port, IPs, or CIDRs
INTELLIGENT_TRACKER_ALLOWED_HOSTS=
# Optional byte cap for remote archive pulls and multipart uploads (default: 100 MiB)
TRACKER_MAX_VIDEO_ARCHIVE_BYTES=104857600
```

When `INTELLIGENT_TRACKER_BASE_URL` is configured, cameras with a blank `stream_url` automatically inherit `<base_url>/live/<camera_id>/` and poll `<base_url>/api/cameras/<camera_id>/telemetry`. All outbound HTTP(S) targets (streams, telemetry, video proxy, and archive pulls) pass through `intelligent_tracker_hub/api/_ssrf.py`, which blocks loopback, RFC1918 private, multicast, reserved, and IPv4-mapped IPv6 addresses by default, never follows HTTP `3xx` redirects, and rejects cloud metadata hosts (`metadata.google.internal`, `*.internal`) and link-local IPs unconditionally. Trusted local/LAN edge nodes must be opted in explicitly via `INTELLIGENT_TRACKER_ALLOWED_HOSTS` (e.g. `192.168.10.20,10.0.0.0/24,edge.local:8080`). Explicit per-camera `Camera.stream_url` overrides (including `mock://`) always take precedence. The dashboard toolbar reports `LIVE`, `SIM`, or `DEGRADED` status dynamically with a **Retry Live Feed** control and keeps `?mock=1` available on API endpoints for preview/tests.

The Hub uses constant-time comparison (`hmac.compare_digest`) to prevent timing side-channel attacks and fails closed when the secret, signature, or timestamp is missing, malformed, or expired.

#### B. Location & Camera Scaffolding
Every camera connected to an edge node is mapped hierarchically under a physical site:
1. **Physical Site:** Registered in `location_management.models.Location`.
2. **Camera Entity:** Registered in `intelligent_tracker_hub.models.Camera`:
   - `camera_id`: Unique slug identifier (e.g., `cam-north-gate-01`).
   - `site`: Foreign Key to `Location`.
   - `stream_url`: Edge MJPEG endpoint (e.g., `http://192.168.1.100:8000/stream/cam_01`).
   - `status`: Dynamic state (`ONLINE`, `OFFLINE`, `CONNECTING`, `DEGRADED`).
   - `fps` & `resolution`: Current stream parameters.

---

### 3. Hub REST API Surface Specification

#### A. Security Webhook Ingestion
- **Endpoint:** `POST /api/v1/security/events/`
- **Authentication:** Mandatory `X-Tracker-Timestamp` and `X-Tracker-Signature` headers (`sha256=<hex>` or raw `<hex>`):
  $$\text{HMAC-SHA256}(\text{INTELLIGENT\_TRACKER\_SECRET\_KEY}, \text{"<timestamp>."} + \text{raw\_json\_body})$$
- **Payload Schema:**
  ```json
  {
    "event_id": "c73a812b-31d7-46f0-9a22-9bc5ef9f3a12",
    "event_type": "IntrusionAlert",
    "site_id": 1,
    "site_code": "HQ-01",
    "camera_id": "cam-north-gate-01",
    "timestamp": "2026-10-28T21:00:00Z",
    "severity": "HIGH",
    "snapshot_base64": "/9j/4AAQSkZJRg...",
    "metadata": {
      "zone_name": "Perimeter North",
      "dwell_seconds": 14.5,
      "confidence": 0.94,
      "entity_id": "track_42"
    }
  }
  ```
- **Supported Event Types:** `IntrusionAlert`, `RestrictedEntityAlert`, `OccupancyThresholdEvent`, `FallDetectedAlert`, `LoiteringAlert`, `LineCrossAlert`.
- **Hub Processing:** Creates a `SecurityEvent` record, stores evidence thumbnails, logs an immutable entry in `SecurityAuditLog`, and broadcasts real-time alerts to active SOC operators.

#### B. CRM Whitelist Delta-Sync API
- **Endpoint:** `GET /api/v1/security/whitelist/?site_id={site_id}`
- **Authentication:** Mandatory `X-Tracker-Timestamp` and `X-Tracker-Signature` headers computed over `f"{timestamp}." + QUERY_STRING` (or non-empty request body). Session authentication is **not** accepted on this endpoint (`permission_classes = [AllowAny]`, `authentication_classes = []`, HMAC-gated).
- **Delta-Sync Caching Protocol:**
  - **ETag Validation:** The edge node supplies `If-None-Match: "<version_hash>"` (strong quoted SHA-256 ETag returned in the `ETag` response header with `Cache-Control: private, must-revalidate, max-age=10`). If the active site credentials have not changed, the Hub immediately responds with **`HTTP 304 Not Modified`** (0 payload bytes), eliminating WAN bandwidth overhead.
  - **Incremental Sync:** The edge node can optionally supply `?since=<iso-timestamp>` to fetch only credentials updated at or after that timestamp.
- **Payload Schema:**
  ```json
  {
    "site_id": 1,
    "site_code": "HQ-01",
    "version_hash": "d41d8cd98f00b204e9800998ecf8427e...",
    "server_time": "2026-10-28T21:00:00+00:00",
    "total_count": 42,
    "whitelist": [
      {
        "contact_id": 105,
        "full_name": "Alice Smith",
        "first_name": "Alice",
        "last_name": "Smith",
        "email": "alice@example.com",
        "phone": "+15551234567",
        "company_name": "Acme Corp",
        "security_clearance": "STAFF",
        "security_tag": "Engineering",
        "license_plate": "ABC1234",
        "normalized_license_plate": "ABC1234",
        "valid_from": "2026-01-01T08:00:00Z",
        "valid_until": "2026-12-31T18:00:00Z",
        "is_pass_valid": true,
        "is_banned": false,
        "presence_status": "off_premises",
        "face_profile_photo_url": "/media-files/crm/faces/alice.jpg",
        "face_embedding_vector": [0.045, -0.112, 0.089],
        "updated_at": "2026-10-28T20:55:00Z"
      }
    ],
    "revoked_ids": [201, 204]
  }
  ```
- **Security Pruning:** Expired temporary visitor passes are automatically omitted from `whitelist` and reported in `revoked_ids` for edge deny-list purging. Banned or watchlisted entities are flagged with `"security_clearance": "BANNED"` and `"is_banned": true`, arming the edge node to intercept unauthorized entries.

#### C. Gate Access Event Ingestion
- **Endpoint:** `POST /api/v1/security/access/`
- **Authentication:** Mandatory `X-Tracker-Timestamp` and `X-Tracker-Signature` headers (`HMAC-SHA256(secret, f"{timestamp}." + raw_json_body)`).
- **Payload Schema:**
  ```json
  {
    "queue_id": "evt-gate-001",
    "site_id": 1,
    "site_code": "HQ-01",
    "camera_id": "cam-gate-01",
    "contact_id": 105,
    "license_plate": "ABC1234",
    "security_tag": "TAG-105",
    "direction": "ENTRY",
    "verification_method": "face",
    "confidence": 0.92,
    "access_granted": true,
    "denial_reason": "",
    "timestamp": "2026-10-28T21:05:00Z",
    "snapshot_base64": "/9j/4AAQSkZJRg...",
    "metadata": {}
  }
  ```
  - `direction`: `"ENTRY"` or `"EXIT"` (default `"ENTRY"`).
  - `verification_method`: `"face"`, `"plate"`, `"tag"`, or `"manual"` (default `"face"`).
  - `queue_id` (optional, also accepted inside `metadata.queue_id`): Deduplicates offline outbox retries; duplicate deliveries return `HTTP 200 OK` with `"deduplicated": true` and `X-Idempotent-Replay: true`.
- **Hub Processing:**
  1. Records the access event in `VisitorAccessLog`.
  2. Updates `crm.Contact` presence via `check_in()` on `ENTRY` or `check_out()` on `EXIT` with `last_seen_at` and `last_seen_location`.
  3. Records a `SECURITY_ACCESS` touchpoint in `crm.InteractionLog`.
  4. Dispatches bilingual host arrival notifications (EN/ES) via `intelligent_tracker_hub.notifications.send_visitor_arrival_notification`.
  5. Automatically escalates unauthorized or banned intrusion attempts to `SecurityEvent` (`RestrictedEntityAlert`, `CRITICAL`).

#### D. Live Stream Reverse Proxy Gateway
- **Endpoint:** `GET /api/v1/security/stream/live/<camera_id>/`
- **Purpose:** Solves the **NAT/WAN traversal barrier**. Browser clients cannot reach private camera IP addresses (`192.168.x.x`). The Hub acts as an authenticated reverse proxy, multiplexing a single edge stream to authorized operators.
- **Format:** `multipart/x-mixed-replace; boundary=frame` (MJPEG).
- **Graceful Fallback:** If the edge camera is offline, unreachable, or configured with `mock://`, the Hub automatically activates an internal synthetic surveillance stream generator with live timestamps and simulated tracking bounding boxes.

#### E. Video Evidence Ingestion & Zero-Copy Proxy Gateway (`video_gallery`)
- **Zero-Copy Registration:** `POST /api/v1/gallery/register/`
  - Edge nodes register video clips by reference URL without duplicating heavy MP4 bytes onto the Hub disk.
  - Links ground-plane homography trajectories directly to the incident record.
- **On-Demand Range Proxy:** `GET /api/v1/gallery/stream/<video_id>/`
  - Proxies streaming requests with **HTTP 206 Partial Content** / Range request headers directly to browser clients for instant scrubbing and playback.
- **Compliance Archival Hold:** `POST /api/v1/gallery/archive/<video_id>/`
  - Pulls the remote MP4 into central storage for permanent legal holds, with SHA-256 integrity checksum verification and `?force=true` self-healing repair.

---

### 4. Edge Node (`intelligent-tracker`) Configuration Reference

Edge nodes connect to this Hub by providing the Hub's base URL and shared secret.

#### Sample Edge Configuration (`configs/hub_connection.yaml` or `.env`)
```yaml
enterprise_hub:
  enabled: true
  base_url: "https://hub.example.com"
  site_id: 1
  secret_key: "replace-with-a-cryptographically-secure-random-token"
  sync_interval_seconds: 300
  heartbeat_interval_seconds: 15
```

#### Sample Outbound Webhook Dispatch (Python on Edge)
```python
import hmac
import hashlib
import json
import urllib.request
import uuid
from datetime import datetime, timezone

def dispatch_security_alert(hub_url, site_id, camera_id, secret_key, event_type, metadata, snapshot_b64=None):
    ts = datetime.now(timezone.utc).isoformat()
    payload = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "site_id": site_id,
        "camera_id": camera_id,
        "timestamp": ts,
        "snapshot_base64": snapshot_b64,
        "metadata": metadata,
    }
    json_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    canonical = f"{ts}.".encode("utf-8") + json_bytes
    signature = hmac.new(secret_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()

    req = urllib.request.Request(
        f"{hub_url}/api/v1/security/events/",
        data=json_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Tracker-Timestamp": ts,
            "X-Tracker-Signature": f"sha256={signature}",
            "User-Agent": "IntelligentTracker-Edge/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        return response.status == 201
```

#### Sample Whitelist Delta-Sync Poller (Python on Edge)
```python
import hmac
import hashlib
import urllib.request
import json
from datetime import datetime, timezone

def fetch_whitelist_delta(hub_url, site_id, secret_key, last_etag=None):
    query = f"site_id={site_id}"
    url = f"{hub_url}/api/v1/security/whitelist/?{query}"
    req = urllib.request.Request(url, method="GET")

    ts = datetime.now(timezone.utc).isoformat()
    canonical = f"{ts}.{query}".encode("utf-8")
    sig = hmac.new(secret_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    req.add_header("X-Tracker-Timestamp", ts)
    req.add_header("X-Tracker-Signature", f"sha256={sig}")

    if last_etag:
        req.add_header("If-None-Match", last_etag)

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            new_etag = resp.headers.get("ETag")
            data = json.loads(resp.read().decode("utf-8"))
            return new_etag, data.get("whitelist", []), data.get("revoked_ids", [])
    except urllib.error.HTTPError as e:
        if e.code == 304:
            # Whitelist unchanged; 0 bytes transferred
            return last_etag, None, []
        raise
```

---

### 5. Offline Autonomous Resilience (`TrackerDB`)

During WAN disconnects or cloud infrastructure maintenance, the edge node continues autonomous security operations:

```
[Camera Recognition] 
         │
         ▼
[Check Local SQLite Cache: local_whitelist]
   ├─► IF Valid: Open Gate ──► [Record in offline_access_queue (synced=0)]
   └─► IF Unknown/Banned: Deny ──► [Record in offline_access_queue (synced=0)]
                                                   │
   [WAN Connection Restored] ◄─────────────────────┘
         │
         ▼
[POST /api/v1/security/access/ in Batches] ──► [Mark synced=1]
```

Full database DDL, schema definitions, and index designs are specified in:
[**`INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md`**](INTELLIGENT_TRACKER_OFFLINE_DB_SPEC.md).

---

### 6. Verification & Scenario Matrix

| Scenario / Objective | Mode / Inputs | Target Protocol / Endpoint | Verification Command |
| :--- | :--- | :--- | :--- |
| **System Diagnostics** | Django System Check | Core Settings & Models | `python manage.py check` |
| **Security Webhook Ingestion** | HMAC Signed Payload | `POST /api/v1/security/events/` | `pytest tests/test_intelligent_tracker_hub.py -k test_security_event_webhook` |
| **Whitelist ETag Caching** | ETag & 304 Validation | `GET /api/v1/security/whitelist/` | `pytest tests/test_intelligent_tracker_hub.py -k test_whitelist_delta_sync` |
| **Live Stream Reverse Proxy** | MJPEG Stream Ingestion | `GET /api/v1/security/stream/live/<id>/` | `pytest tests/test_intelligent_tracker_hub.py -k test_live_stream_proxy` |
| **Zero-Copy Video Stream** | HTTP 206 Range Proxy | `GET /api/v1/gallery/stream/<id>/` | `pytest tests/test_intelligent_tracker_hub.py -k test_video_stream_gateway` |
| **Full Security Hub Suite** | 120 Tests (129 total collected) | All Hub API Views & Models | `pytest tests/tracker/ -v` |
| **Full Repository Test Suite** | 635 Tests (738 total collected) | Repository-wide Verification | `pytest -q` |

