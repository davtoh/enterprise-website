import json
import uuid
from unittest.mock import patch, MagicMock
from asgiref.sync import async_to_sync
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from intelligent_tracker_hub.models import (
    SecurityEvent,
    SecurityEventType,
    SecuritySeverity,
    SecurityAuditLog,
)
from intelligent_tracker_hub.security import WebhookDispatcher
from video_gallery.models import VideoGallery, VideoItem
from .conftest import SAMPLE_PNG_BASE64


def _read_stream(response) -> bytes:
    async def _collect():
        return b"".join([chunk async for chunk in response])

    return async_to_sync(_collect)()


def _zero_copy_payload(event, site_code: str) -> bytes:
    return json.dumps(
        {
            "event_id": str(event.event_id),
            "title": "Intrusion Sliced Clip - Cam North 01",
            "source_url": "http://192.168.1.150:8000/clips/intrusion_101.mp4",
            "site_code": site_code,
            "camera_id": "cam-north-01",
            "duration_seconds": 18.5,
            "thumbnail_base64": SAMPLE_PNG_BASE64,
            "trajectory": [
                {"x": 10.5, "y": 20.3, "t": 0.0},
                {"x": 12.0, "y": 22.4, "t": 1.5},
                {"x": 14.8, "y": 25.1, "t": 3.0},
            ],
            "metadata": {"zone": "Perimeter North", "confidence": 0.96},
        }
    ).encode("utf-8")


def test_video_evidence_zero_copy_register(client, test_location):
    """
    Validates zero-copy lightweight video evidence registration without disk bloat.
    """
    event = SecurityEvent.objects.create(
        event_id=uuid.uuid4(),
        event_type=SecurityEventType.INTRUSION,
        site=test_location,
        camera_id="cam-north-01",
        severity=SecuritySeverity.HIGH,
    )
    raw_json = _zero_copy_payload(event, test_location.code)
    _, headers = WebhookDispatcher().sign_payload(raw_json)

    url = reverse("intelligent_tracker_api:video_gallery_register")
    response = client.post(
        url,
        data=raw_json,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=headers["X-Tracker-Timestamp"],
    )

    assert response.status_code == 201
    resp_data = response.json()
    assert resp_data["status"] == "success"
    video_id = resp_data["video_id"]
    assert resp_data["stream_gateway_url"] == f"/api/v1/gallery/stream/{video_id}/"

    # Verify VideoItem created with zero copy
    video_item = VideoItem.objects.get(id=video_id)
    assert video_item.title == "Intrusion Sliced Clip - Cam North 01"
    assert video_item.source_type == VideoItem.SOURCE_MP4
    assert video_item.embed_url == "http://192.168.1.150:8000/clips/intrusion_101.mp4"
    assert not bool(video_item.video_file)  # Zero disk duplication!
    assert bool(video_item.thumbnail)  # Thumbnail was decoded and saved

    # Verify linkage to SecurityEvent
    event.refresh_from_db()
    assert event.video_evidence == video_item
    assert len(event.metadata["trajectory"]) == 3
    assert event.metadata["video_duration"] == 18.5
    assert event.metadata["video_registered"] is True

    # Verify audit log
    assert SecurityAuditLog.objects.filter(signature_valid=True, endpoint=url).exists()


def test_video_evidence_register_tampered_hmac(client, db):
    """
    Validates HMAC verification failure on tampered registration payload.
    """
    payload = {
        "title": "Unauthorized Registration",
        "source_url": "http://edge/clip.mp4",
    }
    url = reverse("intelligent_tracker_api:video_gallery_register")
    response = client.post(
        url,
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE="tampered_signature_hex_12345",
    )
    assert response.status_code == 401


def test_video_evidence_stream_gateway_remote_proxy(client, db):
    """Validates on-demand streaming reverse proxy with range forwarding."""
    gallery = VideoGallery.objects.create(name="Proxy Gallery", slug="proxy-gallery")
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Remote Edge Clip",
        source_type=VideoItem.SOURCE_MP4,
        embed_url="http://192.168.1.50:8000/clips/event_99.mp4",
    )

    mock_resp = MagicMock()
    mock_resp.status_code = 206
    mock_resp.headers = {
        "Content-Type": "video/mp4",
        "Content-Range": "bytes 0-15/100",
        "Content-Length": "16",
        "Accept-Ranges": "bytes",
    }
    mock_resp.iter_content.return_value = [b"STREAMED_CHUNK_A", b"STREAMED_CHUNK_B"]

    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.1.50"]),
        patch("intelligent_tracker_hub.api_views.requests.get", return_value=mock_resp) as mock_get,
    ):
        url = reverse("intelligent_tracker_api:video_gallery_stream", kwargs={"video_id": item.id})
        response = client.get(url, HTTP_RANGE="bytes=0-15")

        assert response.status_code == 206
        assert response["Content-Range"] == "bytes 0-15/100"
        assert response["Content-Length"] == "16"
        content = _read_stream(response)
        assert content == b"STREAMED_CHUNK_ASTREAMED_CHUNK_B"
        mock_get.assert_called_once()
        mock_resp.close.assert_called_once()


def test_video_evidence_stream_gateway_local_archived(client, db):
    """Validates streaming gateway on locally archived file with byte-range slicing."""
    gallery = VideoGallery.objects.create(name="Vault Gallery", slug="vault-gallery")
    video_content = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Archived Local Clip",
        source_type=VideoItem.SOURCE_MP4,
        video_file=ContentFile(video_content, name="sample_vault.mp4"),
    )

    url = reverse("intelligent_tracker_api:video_gallery_stream", kwargs={"video_id": item.id})

    # Full request
    resp_full = client.get(url)
    assert resp_full.status_code == 200
    assert _read_stream(resp_full) == video_content

    # Range request (bytes 5-15)
    resp_range = client.get(url, HTTP_RANGE="bytes=5-15")
    assert resp_range.status_code == 206
    assert resp_range["Content-Range"] == f"bytes 5-15/{len(video_content)}"
    assert resp_range["Content-Length"] == "11"
    assert _read_stream(resp_range) == b"56789ABCDEF"


def test_video_evidence_upload_multipart(client, auth_user, test_location):
    """Validates traditional multipart/form-data upload for isolated edge nodes."""
    client.force_login(auth_user)
    dummy_file = SimpleUploadedFile("direct_evidence.mp4", b"BINARY_MP4_DIRECT_BYTES", content_type="video/mp4")

    url = reverse("intelligent_tracker_api:video_gallery_upload")
    response = client.post(
        url,
        {
            "file": dummy_file,
            "title": "Direct Multipart Incident Clip",
            "site_code": test_location.code,
            "camera_id": "cam-direct-01",
        },
        format="multipart",
    )
    assert response.status_code == 201
    resp_data = response.json()
    assert resp_data["status"] == "success"
    video_id = resp_data["video_id"]

    item = VideoItem.objects.get(id=video_id)
    assert item.title == "Direct Multipart Incident Clip"
    assert bool(item.video_file) is True


def test_event_detail_view_renders_video_evidence(client, auth_user, test_location):
    """
    Validates that event detail view renders HTML5 video player and trajectory telemetry.
    """
    client.force_login(auth_user)
    gallery = VideoGallery.objects.create(name="Detail Gallery", slug="detail-gallery")
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Intrusion Video Detail",
        source_type=VideoItem.SOURCE_MP4,
        embed_url="http://192.168.1.50:8000/clips/test_detail.mp4",
    )
    event = SecurityEvent.objects.create(
        event_id=uuid.uuid4(),
        event_type=SecurityEventType.INTRUSION,
        site=test_location,
        camera_id="cam-detail-01",
        severity=SecuritySeverity.CRITICAL,
        video_evidence=item,
        metadata={
            "trajectory": [{"x": 1, "y": 2}, {"x": 3, "y": 4}],
            "dwell_seconds": 10.0,
        },
    )

    url = reverse("intelligent_tracker_hub:event_detail", kwargs={"event_id": event.event_id})
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert "Video Evidence Stream" in html
    assert f"/api/v1/gallery/stream/{item.id}/" in html
    assert "Archive to Cloud Vault" in html
    assert "Ground-Plane Homography Trajectory" in html
    assert "2 Waypoints" in html

