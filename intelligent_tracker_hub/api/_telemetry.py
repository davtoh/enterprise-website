"""Pure telemetry normalization, URL safety, and synthetic fallback helpers."""

import ipaddress
import math
from urllib.parse import quote, urlsplit, urlunsplit

from django.conf import settings

from ..models import Camera, SecurityEvent

_BLOCKED_METADATA_HOSTS = {"metadata.google.internal", "metadata"}
_MOCK_SCHEMES = ("mock://", "simulated://")


def is_remote_edge_url(stream_url: str) -> bool:
    """Return True when stream_url points to a non-mock HTTP(S) edge endpoint."""
    if not stream_url or stream_url.startswith(_MOCK_SCHEMES):
        return False
    parsed = urlsplit(stream_url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in ("http", "https") or not host or host in _BLOCKED_METADATA_HOSTS:
        return False
    try:
        if ipaddress.ip_address(host).is_link_local:
            return False
    except ValueError:
        pass
    return True


def get_tracker_base_url() -> str:
    """Return normalized, SSRF-safe global INTELLIGENT_TRACKER_BASE_URL or empty string."""
    raw = (getattr(settings, "INTELLIGENT_TRACKER_BASE_URL", "") or "").strip().rstrip("/")
    return raw if is_remote_edge_url(raw) else ""


def resolve_camera_stream_url(camera: Camera | None) -> str:
    """Resolve effective stream URL: per-camera override wins over global base URL."""
    if not camera:
        return ""
    cam_url = (camera.stream_url or "").strip()
    if cam_url:
        if cam_url.startswith(_MOCK_SCHEMES):
            return cam_url
        return cam_url if is_remote_edge_url(cam_url) else ""
    base_url = get_tracker_base_url()
    camera_id = (camera.camera_id or "").strip()
    if base_url and camera_id:
        return f"{base_url}/live/{quote(camera_id, safe='-_.')}/"
    return ""


def build_tracker_status_summary(cameras) -> dict:
    """Summarize global base URL configuration and per-camera connection modes."""
    raw_base = (getattr(settings, "INTELLIGENT_TRACKER_BASE_URL", "") or "").strip().rstrip("/")
    base_url = raw_base if is_remote_edge_url(raw_base) else ""
    remote_count = 0
    mock_count = 0
    for cam in cameras:
        if is_remote_edge_url(resolve_camera_stream_url(cam)):
            remote_count += 1
        else:
            mock_count += 1
    if remote_count > 0 and mock_count == 0:
        mode = "live"
    elif remote_count > 0:
        mode = "mixed"
    else:
        mode = "simulated"
    return {
        "base_url": base_url,
        "base_url_configured": bool(base_url),
        "base_url_invalid": bool(raw_base) and not base_url,
        "remote_camera_count": remote_count,
        "mock_camera_count": mock_count,
        "mode": mode,
    }


def build_edge_telemetry_url(camera: Camera | None, stream_url: str | None = None) -> str:
    """Derive the companion edge REST telemetry URL from resolved or Camera.stream_url."""
    if not camera:
        return ""
    effective_url = resolve_camera_stream_url(camera) if stream_url is None else stream_url
    if not is_remote_edge_url(effective_url):
        return ""
    parsed = urlsplit(effective_url)
    safe_id = quote(camera.camera_id, safe="-_.")
    return urlunsplit((parsed.scheme, parsed.netloc, f"/api/cameras/{safe_id}/telemetry", "", ""))


def normalize_edge_track(raw: dict) -> dict:
    """Normalize an edge telemetry track payload into the Hub HUD contract."""
    track_id = raw.get("track_id", raw.get("id"))
    category = raw.get("category") or raw.get("clearance") or "UNKNOWN"
    track_status = raw.get("status") or ("intrusion" if category == "RESTRICTED" else "authorized")
    color = raw.get("color") or ("#ef4444" if track_status == "intrusion" else "#10b981")
    return {
        "track_id": track_id,
        "label": raw.get("label") or raw.get("entity_name") or f"Track {track_id}",
        "entity_name": raw.get("entity_name") or raw.get("label") or "",
        "category": category,
        "clearance": raw.get("clearance") or category,
        "confidence": raw.get("confidence"),
        "bbox": raw.get("bbox", []),
        "centroid": raw.get("centroid"),
        "ground_pos": raw.get("ground_pos"),
        "velocity": raw.get("velocity"),
        "status": track_status,
        "color": color,
        "dwell_seconds": raw.get("dwell_seconds", raw.get("dwell_time", 0.0)),
    }


def normalize_edge_telemetry(payload: dict, camera: Camera, now) -> dict:
    """Map an upstream edge telemetry JSON payload to the Hub response schema."""
    tracks = [normalize_edge_track(t) for t in payload.get("active_tracks", []) if isinstance(t, dict)]
    return {
        "camera_id": camera.camera_id,
        "camera_name": camera.name,
        "site_id": camera.site_id,
        "site_name": camera.site.name if camera.site else "",
        "status": payload.get("status", camera.status),
        "is_alive": camera.is_alive,
        "fps": payload.get("fps", camera.fps),
        "resolution": payload.get("resolution", camera.resolution),
        "timestamp": payload.get("timestamp") or now.isoformat(),
        "active_tracks": tracks,
        "zones": payload.get("zones", []),
        "tripwires": payload.get("tripwires", []),
        "recent_alerts": payload.get("recent_alerts", []),
        "source": "edge-proxy",
        "edge_reachable": True,
    }


def _build_staff_track(now) -> dict:
    """Build the animated synthetic authorized staff track."""
    t = now.timestamp() * 0.5
    norm_x = round(0.40 + 0.20 * math.sin(t), 3)
    norm_y = round(0.40 + 0.15 * math.cos(t * 0.7), 3)
    bbox = [
        round(max(0.05, norm_y - 0.175), 3),
        round(max(0.05, norm_x - 0.07), 3),
        round(min(0.95, norm_y + 0.175), 3),
        round(min(0.95, norm_x + 0.07), 3),
    ]
    return {
        "track_id": 42,
        "label": "Authorized Staff",
        "entity_name": "Authorized Staff",
        "category": "STAFF",
        "clearance": "STAFF",
        "confidence": 0.97,
        "bbox": bbox,
        "centroid": [norm_x, norm_y],
        "ground_pos": [round(norm_x * 10.0, 2), round(norm_y * 6.0, 2)],
        "velocity": [round(0.1 * math.cos(t), 3), round(-0.075 * math.sin(t * 0.7), 3)],
        "status": "authorized",
        "color": "#10b981",
        "dwell_seconds": round(12.5 + (now.second % 30), 1),
    }


def _build_alert_track(event: SecurityEvent) -> dict:
    """Build a synthetic intrusion track for an unresolved SecurityEvent."""
    return {
        "track_id": 99,
        "label": event.get_event_type_display(),
        "entity_name": event.entity_id or "Unknown Subject",
        "category": "RESTRICTED",
        "clearance": "RESTRICTED",
        "confidence": event.confidence or 0.94,
        "bbox": [0.25, 0.65, 0.65, 0.85],
        "centroid": [0.75, 0.45],
        "ground_pos": [7.5, 2.7],
        "velocity": [0.0, 0.0],
        "status": "intrusion",
        "color": "#ef4444",
        "dwell_seconds": event.dwell_seconds or 18.0,
        "event_id": str(event.event_id),
    }


def _build_recent_alert(event: SecurityEvent) -> dict:
    """Serialize an unresolved SecurityEvent into the telemetry recent_alerts contract."""
    return {
        "event_id": str(event.event_id),
        "event_type": event.event_type,
        "severity": event.severity,
        "zone_name": event.zone_name or "Main Perimeter",
        "timestamp": event.timestamp.isoformat(),
    }


def build_synthetic_telemetry(
    camera: Camera | None,
    camera_id: str,
    now,
    *,
    fallback_reason: str | None = None,
) -> dict:
    """Construct fallback synthetic telemetry matching the Hub & edge REST schema."""
    event = SecurityEvent.objects.filter(camera_id=camera_id, is_resolved=False).order_by("-timestamp").first()
    active_tracks = [_build_staff_track(now)] + ([_build_alert_track(event)] if event else [])
    zone_name = event.zone_name if event else "Main Perimeter"
    payload = {
        "camera_id": camera_id,
        "camera_name": camera.name if camera else camera_id,
        "site_id": camera.site_id if camera else None,
        "site_name": camera.site.name if (camera and camera.site) else "",
        "status": camera.status if camera else "ONLINE",
        "is_alive": camera.is_alive if camera else True,
        "fps": camera.fps if camera else 30,
        "resolution": camera.resolution if camera else "1920x1080",
        "timestamp": now.isoformat(),
        "active_tracks": active_tracks,
        "zones": [{"name": zone_name, "status": "ALARM" if event else "CLEAR", "occupancy": len(active_tracks)}],
        "tripwires": [],
        "recent_alerts": [_build_recent_alert(event)] if event else [],
        "source": "synthetic-mock",
        "edge_reachable": False,
    }
    if fallback_reason:
        payload["fallback_reason"] = fallback_reason
    return payload
