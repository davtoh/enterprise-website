from datetime import timezone as dt_timezone
import hashlib
import hmac
import logging
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from crm.models import Contact, SecurityClearance
from ..serializers import CRMContactWhitelistItemSerializer
from ..security import get_tracker_secret_key, verify_hmac_signature, verify_timestamped_hmac
from ._helpers import get_signature_header, get_timestamp_header, resolve_site_location

logger = logging.getLogger(__name__)

__all__ = ["WhitelistDeltaSyncApiView"]


def _authenticate_whitelist_request(request, signature_header: str, timestamp_header: str) -> Response | None:
    """Validate active Django session or HMAC signature for whitelist delta sync."""
    if request.user.is_authenticated:
        return None
    if not signature_header:
        return Response(
            {"error": "Unauthorized", "detail": "HMAC signature or authenticated user required."},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    query_bytes = request.META.get("QUERY_STRING", "").encode("utf-8")
    if timestamp_header:
        valid = (
            verify_timestamped_hmac(request.body, signature_header, timestamp_header=timestamp_header)
            or verify_timestamped_hmac(b"", signature_header, timestamp_header=timestamp_header)
            or verify_timestamped_hmac(query_bytes, signature_header, timestamp_header=timestamp_header)
        )
    else:
        expected_key = get_tracker_secret_key()
        valid = (
            verify_hmac_signature(request.body, signature_header)
            or verify_hmac_signature(b"", signature_header)
            or verify_hmac_signature(query_bytes, signature_header)
            or hmac.compare_digest(signature_header, expected_key)
        )
    if valid:
        return None
    return Response(
        {"error": "Unauthorized", "detail": "Invalid HMAC signature."},
        status=status.HTTP_401_UNAUTHORIZED,
    )


def _resolve_whitelist_site(site_id: str | None, site_code: str | None):
    """Resolve optional site location from query parameters without failing on non-numeric IDs."""
    site_id_int = None
    if site_id:
        try:
            site_id_int = int(site_id)
        except (ValueError, TypeError):
            site_id_int = None
    return resolve_site_location(site_id_int, site_code)


def _build_whitelist_queryset(since_param: str | None, now):
    """Filter active/banned contacts and apply optional ?since= incremental cutoff."""
    qs = Contact.objects.select_related("company").all()
    qs = qs.exclude(
        ~Q(security_clearance=SecurityClearance.BANNED),
        valid_until__isnull=False,
        valid_until__lt=now,
    )
    qs = qs.exclude(
        ~Q(security_clearance=SecurityClearance.BANNED),
        valid_from__isnull=False,
        valid_from__gt=now,
    )
    if since_param:
        try:
            since_clean = since_param.strip().replace(" ", "+").replace("Z", "+00:00")
            since_dt = parse_datetime(since_clean) or timezone.datetime.fromisoformat(since_clean)
            if timezone.is_naive(since_dt):
                since_dt = timezone.make_aware(since_dt, dt_timezone.utc)
            qs = qs.filter(updated_at__gte=since_dt)
        except Exception as exc:
            logger.warning("Invalid ?since timestamp format '%s': %s", since_param, exc)
    return qs


def _compute_whitelist_etag(contacts: list) -> tuple[str, str]:
    """Compute deterministic SHA-256 version hash and quoted HTTP ETag header value."""
    hash_input = [
        f"{c.id}:{c.updated_at.isoformat() if c.updated_at else ''}:{c.security_clearance}:{c.license_plate}"
        for c in contacts
    ]
    version_hash = hashlib.sha256(";".join(hash_input).encode("utf-8")).hexdigest()
    return version_hash, f'"{version_hash}"'


def _get_revoked_contact_ids(now) -> list[int]:
    """Return deduplicated IDs of banned or expired contacts for edge deny-list purge."""
    banned_ids = list(
        Contact.objects.filter(security_clearance=SecurityClearance.BANNED).values_list("id", flat=True)
    )
    expired_ids = list(
        Contact.objects.filter(valid_until__isnull=False, valid_until__lt=now).values_list("id", flat=True)
    )
    return list(set(banned_ids + expired_ids))


class WhitelistDeltaSyncApiView(APIView):
    """
    High-Performance CRM Contact Whitelist Delta-Sync API for edge AI vision nodes.
    Supports HTTP ETag (If-None-Match), returning 304 Not Modified with 0 bytes if credentials have not changed.
    Supports ?since=<iso_timestamp> for incremental updates.
    Automatically filters out expired temporary visitor passes and handles banned entities.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, *args, **kwargs):
        auth_error = _authenticate_whitelist_request(
            request, get_signature_header(request), get_timestamp_header(request)
        )
        if auth_error:
            return auth_error

        site_code = request.GET.get("site_code")
        site_obj = _resolve_whitelist_site(request.GET.get("site_id"), site_code)
        now = timezone.now()
        contacts = list(_build_whitelist_queryset(request.GET.get("since"), now).order_by("id"))
        version_hash, etag_val = _compute_whitelist_etag(contacts)

        if_none_match = request.headers.get("If-None-Match") or request.META.get("HTTP_IF_NONE_MATCH", "")
        if if_none_match and if_none_match.strip() == etag_val:
            response = HttpResponse(status=status.HTTP_304_NOT_MODIFIED)
            response["ETag"] = etag_val
            response["Cache-Control"] = "private, must-revalidate, max-age=10"
            return response

        serialized = CRMContactWhitelistItemSerializer(contacts, many=True).data
        data = {
            "site_id": site_obj.id if site_obj else None,
            "site_code": site_obj.code if site_obj else (site_code or ""),
            "version_hash": version_hash,
            "server_time": now.isoformat(),
            "total_count": len(serialized),
            "whitelist": serialized,
            "revoked_ids": _get_revoked_contact_ids(now),
        }
        response = Response(data, status=status.HTTP_200_OK)
        response["ETag"] = etag_val
        response["Cache-Control"] = "private, must-revalidate, max-age=10"
        return response
