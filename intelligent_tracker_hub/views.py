import json
import uuid
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import DetailView, ListView, TemplateView

from location_management.models import Location
from .api._telemetry import (
    build_tracker_status_summary,
    get_tracker_base_url,
    is_remote_edge_url,
)
from .models import (
    Camera,
    CameraStatus,
    SecurityAuditLog,
    SecurityEvent,
    SecurityEventType,
    SecuritySeverity,
    VisitorAccessLog,
)


def _parse_site_id(raw_value: str | None) -> int | None:
    """Parse optional site_id query parameter safely to an integer."""
    if not raw_value:
        return None
    try:
        return int(raw_value)
    except (ValueError, TypeError):
        return None


def _build_filtered_events_qs(params, site_id_int: int | None):
    """Apply dashboard query filters to the SecurityEvent queryset."""
    qs = SecurityEvent.objects.select_related("site", "resolved_by").all()
    if site_id_int is not None:
        qs = qs.filter(site_id=site_id_int)
    if params.get("event_type"):
        qs = qs.filter(event_type=params["event_type"])
    if params.get("severity"):
        qs = qs.filter(severity=params["severity"])
    status_filter = params.get("status")
    if status_filter == "unresolved":
        qs = qs.filter(is_resolved=False)
    elif status_filter == "resolved":
        qs = qs.filter(is_resolved=True)
    if params.get("camera_id"):
        qs = qs.filter(camera_id__icontains=params["camera_id"])
    return qs


def _compute_event_kpis() -> dict:
    """Compute top-level security event counts for the SOC header cards."""
    return {
        "total_events": SecurityEvent.objects.count(),
        "unresolved_count": SecurityEvent.objects.filter(is_resolved=False).count(),
        "critical_count": SecurityEvent.objects.filter(
            severity=SecuritySeverity.CRITICAL, is_resolved=False
        ).count(),
        "high_count": SecurityEvent.objects.filter(
            severity=SecuritySeverity.HIGH, is_resolved=False
        ).count(),
    }


def _get_dashboard_cameras(site_id_int: int | None) -> tuple[list[Camera], int]:
    """Load active cameras (auto-provisioning one demo camera if DB is empty)."""
    qs = Camera.objects.filter(is_active=True).select_related("site")
    if site_id_int is not None:
        qs = qs.filter(site_id=site_id_int)
    cameras_list = list(qs)
    if not cameras_list and not Camera.objects.exists():
        base_url = get_tracker_base_url()
        default_cam = Camera.objects.create(
            camera_id="cam-north-gate-01",
            name=_("North Perimeter Gate"),
            stream_url="" if base_url else "mock://",
            status=CameraStatus.OFFLINE if base_url else CameraStatus.ONLINE,
            fps=30,
            resolution="1920x1080",
            last_heartbeat=None if base_url else timezone.now(),
        )
        cameras_list = [default_cam]
    online = sum(1 for c in cameras_list if c.is_alive or c.status == CameraStatus.ONLINE)
    return cameras_list, online


def _get_recent_access_logs(site_id_int: int | None) -> list[VisitorAccessLog]:
    """Fetch the 10 most recent physical gate access logs for optional site filter."""
    qs = VisitorAccessLog.objects.select_related("contact", "site")
    if site_id_int is not None:
        qs = qs.filter(site_id=site_id_int)
    return list(qs.order_by("-timestamp")[:10])


class SecurityStaffRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Restrict Security Hub views to active staff users."""

    def test_func(self):
        user = self.request.user
        return bool(user.is_active and user.is_staff)


class SecurityDashboardView(SecurityStaffRequiredMixin, TemplateView):
    """
    Central Security Operations Center (SOC) dashboard.
    Visualizes edge AI spatial security events, multi-camera live video matrix, and telemetry metrics.
    """

    template_name = "intelligent_tracker_hub/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET
        selected_site_id = params.get("site_id")
        site_id_int = _parse_site_id(selected_site_id)

        events_qs = _build_filtered_events_qs(params, site_id_int)
        page_obj = Paginator(events_qs, 15).get_page(params.get("page", 1))
        cameras_list, cameras_online = _get_dashboard_cameras(site_id_int)
        tracker_status = build_tracker_status_summary(cameras_list)

        ctx.update(_compute_event_kpis())
        ctx.update(
            {
                "page_obj": page_obj,
                "events": page_obj.object_list,
                "cameras": cameras_list,
                "cameras_online": cameras_online,
                "cameras_total": len(cameras_list),
                "active_cameras": len(cameras_list),
                "tracker_status": tracker_status,
                "tracker_base_url": tracker_status["base_url"],
                "tracker_configured": tracker_status["base_url_configured"],
                "recent_access_logs": _get_recent_access_logs(site_id_int),
                "event_types": SecurityEventType.choices,
                "severities": SecuritySeverity.choices,
                "selected_event_type": params.get("event_type") or "",
                "selected_severity": params.get("severity") or "",
                "selected_status": params.get("status") or "",
                "selected_camera_id": params.get("camera_id") or "",
                "selected_site_id": selected_site_id or "",
                "layout_mode": params.get("layout", "grid"),
                "locations": Location.objects.filter(is_active=True),
                "camera_statuses": CameraStatus.choices,
            }
        )
        return ctx


class SecurityEventDetailView(SecurityStaffRequiredMixin, DetailView):
    """
    Detailed inspection view for an individual spatial security event with evidence snapshot and telemetry metadata.
    """

    model = SecurityEvent
    template_name = "intelligent_tracker_hub/event_detail.html"
    context_object_name = "event"
    slug_field = "event_id"
    slug_url_kwarg = "event_id"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["metadata_formatted"] = json.dumps(self.object.metadata, indent=2)
        return ctx


class SecurityEventResolveView(SecurityStaffRequiredMixin, View):
    """
    Operator action to acknowledge and resolve a security event.
    """

    def post(self, request, event_id):
        event = get_object_or_404(SecurityEvent, event_id=event_id)
        notes = request.POST.get("resolution_notes", "").strip()
        event.resolve(request.user, notes=notes)
        messages.success(request, _("Security event %s marked as resolved.") % event.event_id)
        return redirect("intelligent_tracker_hub:event_detail", event_id=event.event_id)


class SecurityAuditLogListView(SecurityStaffRequiredMixin, ListView):
    """
    Audit trail view of webhook requests and HMAC signature validation logs.
    """

    model = SecurityAuditLog
    template_name = "intelligent_tracker_hub/audit_log.html"
    context_object_name = "logs"
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset()
        valid = self.request.GET.get("valid")
        if valid == "true":
            qs = qs.filter(signature_valid=True)
        elif valid == "false":
            qs = qs.filter(signature_valid=False)
        return qs


def _create_simulated_event(post_data) -> SecurityEvent:
    """Create a simulated local SecurityEvent and matching audit log record."""
    event_type = post_data.get("event_type", SecurityEventType.INTRUSION)
    camera_id = post_data.get("camera_id", "cam-north-gate-01")
    zone_name = post_data.get("zone_name", "Perimeter Zone A")
    site_id = post_data.get("site_id")
    site_obj = Location.objects.filter(id=site_id).first() if site_id else None
    severity = (
        SecuritySeverity.CRITICAL
        if event_type == SecurityEventType.FALL_DETECTED
        else SecuritySeverity.HIGH
    )
    event = SecurityEvent.objects.create(
        event_id=uuid.uuid4(),
        event_type=event_type,
        camera_id=camera_id,
        site=site_obj,
        timestamp=timezone.now(),
        metadata={"zone_name": zone_name, "confidence": 0.95, "dwell_seconds": 12.4, "simulated": True},
        severity=severity,
    )
    SecurityAuditLog.objects.create(
        ip_address="127.0.0.1",
        endpoint="/security/simulate/",
        http_method="POST",
        signature_header="simulated-local-dispatch",
        signature_valid=True,
        event_id=str(event.event_id),
        status_code=201,
        raw_payload=f"Simulated local dispatch: {event.event_type} on {camera_id}",
        processed_successfully=True,
    )
    return event


class SecurityMockDispatchView(SecurityStaffRequiredMixin, View):
    """
    Developer/Operator helper tool to simulate an edge AI vision alert payload locally with HMAC signing.
    """

    def post(self, request):
        event = _create_simulated_event(request.POST)
        messages.success(request, _("Simulated security event %s created successfully.") % event.event_id)
        return redirect("intelligent_tracker_hub:dashboard")


def _is_valid_camera_stream_url(stream_url: str) -> bool:
    """Allow empty, mock://, simulated://, or safe non-metadata HTTP(S) camera URLs."""
    if not stream_url or stream_url.startswith(("mock://", "simulated://")):
        return True
    return is_remote_edge_url(stream_url)


def _upsert_camera_from_post(post_data) -> tuple[Camera | None, bool, str]:
    """Validate POST payload and create or update a Camera configuration."""
    camera_id = (post_data.get("camera_id") or "").strip()
    name = (post_data.get("name") or "").strip()
    raw_stream_url = (post_data.get("stream_url") or "").strip()
    stream_url = raw_stream_url if raw_stream_url else ("" if get_tracker_base_url() else "mock://")
    if not camera_id or not name:
        return None, False, _("Camera ID and name are required.")
    if not _is_valid_camera_stream_url(stream_url):
        return None, False, _("Stream URL must be empty, mock://, or a valid HTTP(S) edge endpoint.")
    try:
        fps = max(1, min(120, int(post_data.get("fps") or 30)))
    except (ValueError, TypeError):
        fps = 30
    site_id = _parse_site_id(post_data.get("site_id"))
    site_obj = Location.objects.filter(id=site_id).first() if site_id else None
    raw_status = (post_data.get("status") or CameraStatus.OFFLINE).strip().upper()
    valid_statuses = {choice[0] for choice in CameraStatus.choices}
    cam_status = raw_status if raw_status in valid_statuses else CameraStatus.OFFLINE
    camera, created = Camera.objects.update_or_create(
        camera_id=camera_id,
        defaults={
            "name": name,
            "site": site_obj,
            "stream_url": stream_url,
            "fps": fps,
            "resolution": (post_data.get("resolution") or "1920x1080").strip()[:50],
            "status": cam_status,
            "is_active": post_data.get("is_active", "on") != "off",
        },
    )
    return camera, created, ""


class CameraUpsertView(SecurityStaffRequiredMixin, View):
    """In-page SOC modal handler to register or update an edge camera node."""

    def post(self, request):
        camera, created, error = _upsert_camera_from_post(request.POST)
        if error:
            messages.error(request, error)
        elif created:
            messages.success(request, _("Camera %s registered.") % camera.camera_id)
        else:
            messages.success(request, _("Camera %s updated.") % camera.camera_id)
        dashboard_url = reverse("intelligent_tracker_hub:dashboard")
        anchor = f"#camera={camera.camera_id}" if camera else "#cameras"
        return redirect(f"{dashboard_url}{anchor}")
