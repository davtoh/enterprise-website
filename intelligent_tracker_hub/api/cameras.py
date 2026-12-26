import hmac
import json
import logging
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Camera, CameraStatus
from ..serializers import CameraHeartbeatSerializer, CameraSerializer
from ..security import get_tracker_secret_key, verify_hmac_signature, verify_timestamped_hmac
from ._helpers import (
    get_signature_header,
    get_timestamp_header,
    record_audit_log,
    resolve_site_location,
)

logger = logging.getLogger(__name__)

__all__ = [
    "CameraHeartbeatApiView",
    "CameraViewSet",
]


def _authenticate_heartbeat_request(request, signature_header: str, timestamp_header: str) -> Response | None:
    """Validate authenticated session or HMAC signature (with optional timestamp replay check)."""
    if request.user.is_authenticated:
        return None
    if not signature_header:
        return Response(
            {"error": "Unauthorized", "detail": "HMAC signature or authenticated user required."},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    if timestamp_header:
        valid = verify_timestamped_hmac(request.body, signature_header, timestamp_header=timestamp_header)
    else:
        expected_key = get_tracker_secret_key()
        valid = verify_hmac_signature(request.body, signature_header) or hmac.compare_digest(
            signature_header, expected_key
        )
    if valid:
        return None
    return Response(
        {"error": "Unauthorized", "detail": "Invalid HMAC signature."},
        status=status.HTTP_401_UNAUTHORIZED,
    )


def _upsert_camera_from_heartbeat(data: dict) -> Camera:
    """Create or update a Camera node from validated heartbeat payload."""
    camera_id = data["camera_id"]
    status_val = data.get("status", CameraStatus.ONLINE)
    fps = data.get("fps", 30)
    resolution = data.get("resolution", "1920x1080")
    stream_url = data.get("stream_url", "")
    metadata = data.get("metadata", {})
    site_obj = resolve_site_location(data.get("site_id"), data.get("site_code"))

    camera, created = Camera.objects.get_or_create(
        camera_id=camera_id,
        defaults={
            "name": data.get("name") or f"Camera {camera_id}",
            "site": site_obj,
            "stream_url": stream_url,
            "status": status_val,
            "fps": fps,
            "resolution": resolution,
            "last_heartbeat": timezone.now(),
            "metadata": metadata,
        },
    )
    if not created:
        camera.status = status_val
        camera.fps = fps
        camera.resolution = resolution
        camera.last_heartbeat = timezone.now()
        if stream_url:
            camera.stream_url = stream_url
        if site_obj:
            camera.site = site_obj
        if metadata:
            camera.metadata.update(metadata)
        camera.save()
    return camera


class CameraHeartbeatApiView(APIView):
    """
    Heartbeat receiver endpoint for Edge AI camera nodes.
    Accepts HMAC-SHA256 signature (X-Tracker-Signature) or authenticated session.
    Registers or updates camera connection status and telemetry metrics.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        signature_header = get_signature_header(request)
        timestamp_header = get_timestamp_header(request)
        auth_error = _authenticate_heartbeat_request(request, signature_header, timestamp_header)
        if auth_error:
            return auth_error

        serializer = CameraHeartbeatSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": "Bad Request", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        camera = _upsert_camera_from_heartbeat(serializer.validated_data)
        record_audit_log(
            request,
            signature_header=signature_header,
            signature_valid=True,
            status_code=status.HTTP_200_OK,
            processed_successfully=True,
            raw_payload=json.dumps(request.data),
            event_id=f"heartbeat_{camera.camera_id}",
        )
        return Response(
            {
                "status": "recorded",
                "camera_id": camera.camera_id,
                "camera_name": camera.name,
                "camera_status": camera.status,
                "is_alive": camera.is_alive,
                "last_heartbeat": camera.last_heartbeat.isoformat(),
                "stream_proxy_url": camera.get_stream_proxy_url(),
            },
            status=status.HTTP_200_OK,
        )


class CameraViewSet(viewsets.ModelViewSet):
    """
    CRUD API for registered Cameras in the Enterprise Security Hub.
    """

    queryset = Camera.objects.select_related("site").all()
    serializer_class = CameraSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    filterset_fields = ["site", "status", "is_active"]
    search_fields = ["camera_id", "name", "stream_url"]
