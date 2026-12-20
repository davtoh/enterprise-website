import json
from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from .models import SecurityEvent, SecurityAuditLog, SecuritySeverity, Camera, VisitorAccessLog


@admin.register(SecurityEvent)
class SecurityEventAdmin(admin.ModelAdmin):
    class Media:
        css = {"all": ("intelligent_tracker_hub/css/soc.css",)}

    list_display = (
        "short_uuid",
        "event_type",
        "severity_badge",
        "site",
        "camera_id",
        "timestamp",
        "is_resolved",
        "snapshot_thumb",
    )
    list_filter = ("event_type", "severity", "is_resolved", "site", "timestamp")
    search_fields = ("event_id", "camera_id", "resolution_notes", "metadata")
    readonly_fields = ("event_id", "created_at", "updated_at", "snapshot_thumb_large", "metadata_pretty")
    fieldsets = (
        (
            _("Event Information"),
            {
                "fields": (
                    "event_id",
                    "event_type",
                    "severity",
                    "site",
                    "camera_id",
                    "timestamp",
                )
            },
        ),
        (
            _("Evidence & Telemetry"),
            {
                "fields": (
                    "video_evidence",
                    "snapshot",
                    "snapshot_thumb_large",
                    "metadata_pretty",
                )
            },
        ),
        (
            _("Resolution & Incident Handling"),
            {
                "fields": (
                    "is_resolved",
                    "resolved_by",
                    "resolved_at",
                    "resolution_notes",
                )
            },
        ),
        (
            _("Audit Timestamps"),
            {
                "fields": ("created_at", "updated_at"),
                "classes": ("collapse",),
            },
        ),
    )

    def short_uuid(self, obj):
        return str(obj.event_id)[:8] + "..."
    short_uuid.short_description = _("Event ID")

    def severity_badge(self, obj):
        classes = {
            SecuritySeverity.CRITICAL: "soc-admin-badge-danger",
            SecuritySeverity.HIGH: "soc-admin-badge-warning",
            SecuritySeverity.MEDIUM: "soc-admin-badge-info",
            SecuritySeverity.LOW: "soc-admin-badge-secondary",
        }
        badge_cls = classes.get(obj.severity, "soc-admin-badge-primary")
        return format_html(
            '<span class="soc-admin-badge {}">{}</span>',
            badge_cls,
            obj.severity,
        )
    severity_badge.short_description = _("Severity")

    def snapshot_thumb(self, obj):
        if obj.snapshot:
            return format_html(
                '<img src="{}" class="soc-admin-thumb" />',
                obj.snapshot.url,
            )
        return "-"
    snapshot_thumb.short_description = _("Snapshot")

    def snapshot_thumb_large(self, obj):
        if obj.snapshot:
            return format_html(
                '<img src="{}" class="soc-admin-thumb-lg" />',
                obj.snapshot.url,
            )
        return _("No snapshot uploaded.")
    snapshot_thumb_large.short_description = _("Snapshot Preview")

    def metadata_pretty(self, obj):
        return format_html(
            '<pre class="soc-admin-pre">{}</pre>',
            json.dumps(obj.metadata, indent=2),
        )
    metadata_pretty.short_description = _("Formatted Metadata")


@admin.register(SecurityAuditLog)
class SecurityAuditLogAdmin(admin.ModelAdmin):
    class Media:
        css = {"all": ("intelligent_tracker_hub/css/soc.css",)}

    list_display = (
        "received_at",
        "ip_address",
        "endpoint",
        "http_method",
        "signature_valid_badge",
        "status_code",
        "processed_successfully",
    )
    list_filter = ("signature_valid", "processed_successfully", "status_code", "http_method")
    search_fields = ("event_id", "ip_address", "raw_payload", "error_message")
    readonly_fields = (
        "received_at",
        "ip_address",
        "endpoint",
        "http_method",
        "signature_header",
        "signature_valid",
        "event_id",
        "status_code",
        "error_message",
        "processed_successfully",
        "raw_payload",
    )

    def signature_valid_badge(self, obj):
        if obj.signature_valid:
            return format_html('<span class="soc-admin-status-valid">&#10004; VALID</span>')
        return format_html('<span class="soc-admin-status-invalid">&#10008; INVALID</span>')
    signature_valid_badge.short_description = _("HMAC Status")


@admin.register(Camera)
class CameraAdmin(admin.ModelAdmin):
    class Media:
        css = {"all": ("intelligent_tracker_hub/css/soc.css",)}

    list_display = (
        "name",
        "camera_id",
        "site",
        "status_badge",
        "fps",
        "resolution",
        "last_heartbeat",
        "is_active",
    )
    list_filter = ("status", "site", "is_active")
    search_fields = ("camera_id", "name", "stream_url")
    readonly_fields = ("created_at", "updated_at", "last_heartbeat")

    def status_badge(self, obj):
        classes = {
            "ONLINE": "soc-admin-badge-success",
            "OFFLINE": "soc-admin-badge-secondary",
            "CONNECTING": "soc-admin-badge-amber",
            "DEGRADED": "soc-admin-badge-danger",
        }
        badge_cls = classes.get(obj.status, "soc-admin-badge-secondary")
        return format_html(
            '<span class="soc-admin-badge {}">{}</span>',
            badge_cls,
            obj.get_status_display(),
        )
    status_badge.short_description = _("Status")


@admin.register(VisitorAccessLog)
class VisitorAccessLogAdmin(admin.ModelAdmin):
    class Media:
        css = {"all": ("intelligent_tracker_hub/css/soc.css",)}

    list_display = (
        "short_uuid",
        "contact_display",
        "direction",
        "verification_method",
        "site",
        "camera_id",
        "access_badge",
        "timestamp",
    )
    list_filter = ("direction", "verification_method", "access_granted", "site", "timestamp")
    search_fields = ("access_id", "contact__first_name", "contact__last_name", "recognized_identifier", "camera_id")
    readonly_fields = ("access_id", "created_at", "snapshot_thumb_large", "metadata_pretty")

    def short_uuid(self, obj):
        return str(obj.access_id)[:8] + "..."
    short_uuid.short_description = _("Access ID")

    def contact_display(self, obj):
        if obj.contact:
            return obj.contact.full_name
        return obj.recognized_identifier or _("Unrecognized")
    contact_display.short_description = _("Contact / Entity")

    def access_badge(self, obj):
        if obj.access_granted:
            return format_html('<span class="soc-admin-badge soc-admin-badge-success">{}</span>', _("GRANTED"))
        return format_html('<span class="soc-admin-badge soc-admin-badge-danger">{}</span>', _("DENIED"))
    access_badge.short_description = _("Result")

    def snapshot_thumb_large(self, obj):
        if obj.snapshot:
            return format_html(
                '<img src="{}" class="soc-admin-thumb-lg" />',
                obj.snapshot.url,
            )
        return "-"
    snapshot_thumb_large.short_description = _("Snapshot Preview")

    def metadata_pretty(self, obj):
        return format_html('<pre class="soc-admin-pre">{}</pre>', json.dumps(obj.metadata, indent=2))
    metadata_pretty.short_description = _("Telemetry Metadata (JSON)")

