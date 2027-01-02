"""Tests for video evidence cloud archival, corruption auto-fallback, and forced repair."""

from unittest.mock import MagicMock, patch

from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse

from video_gallery.models import VideoGallery, VideoItem
from .test_video_evidence import _read_stream


def test_video_evidence_archive_action(client, auth_user, db):
    """Validates on-demand dual-mode cloud archival pulling remote video into Hub storage."""
    client.force_login(auth_user)
    gallery = VideoGallery.objects.create(name="Archival Gallery", slug="archival-gallery")
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Edge Clip for Freezing",
        source_type=VideoItem.SOURCE_MP4,
        embed_url="http://192.168.1.50:8000/clips/freeze_me.mp4",
    )

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"Content-Length": "31"}
    mock_resp.iter_content.return_value = [b"FROZEN_MP4_EVIDENCE_BYTES_12345"]

    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.1.50"]),
        patch("intelligent_tracker_hub.api_views.requests.get", return_value=mock_resp),
    ):
        url = reverse("intelligent_tracker_api:video_gallery_archive", kwargs={"video_id": item.id})
        response = client.post(url)
        assert response.status_code == 200
        assert response.json()["status"] == "archived"

        item.refresh_from_db()
        assert bool(item.video_file) is True

        # Second call returns already_archived
        resp2 = client.post(url)
        assert resp2.status_code == 200
        assert resp2.json()["status"] == "already_archived"


def test_video_evidence_corruption_auto_fallback_to_reference(client, db):
    """Deleted or 0-byte local files auto-recover by streaming from the remote source reference."""
    gallery = VideoGallery.objects.create(name="Resilience Gallery", slug="resilience-gallery")
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Corrupted Local Clip",
        source_type=VideoItem.SOURCE_MP4,
        embed_url="http://192.168.1.150:8000/clips/int_42.mp4",
        video_file=ContentFile(b"", name="corrupted_0byte.mp4"),
    )
    assert item.is_local_file_healthy is False
    assert item.direct_media_url == "http://192.168.1.150:8000/clips/int_42.mp4"

    mock_resp = MagicMock(status_code=200)
    mock_resp.headers = {"Content-Type": "video/mp4", "Content-Length": "28", "Accept-Ranges": "bytes"}
    mock_resp.iter_content.return_value = [b"REMOTE_FALLBACK_VIDEO_STREAM"]

    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.1.150"]),
        patch("intelligent_tracker_hub.api_views.requests.get", return_value=mock_resp) as mock_get,
    ):
        url = reverse("intelligent_tracker_api:video_gallery_stream", kwargs={"video_id": item.id})
        response = client.get(url)
        assert response.status_code == 200
        assert response["X-Evidence-Source"] == "edge-fallback"
        assert _read_stream(response) == b"REMOTE_FALLBACK_VIDEO_STREAM"
        mock_get.assert_called_once()
        mock_resp.close.assert_called_once()


def test_video_evidence_forced_repair_from_reference(client, auth_user, db):
    """Operators can force repair a local archive from the remote reference URL via ?force=true."""
    client.force_login(auth_user)
    gallery = VideoGallery.objects.create(name="Repair Gallery", slug="repair-gallery")
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Corrupted File to Repair",
        source_type=VideoItem.SOURCE_MP4,
        embed_url="http://192.168.1.150:8000/clips/int_99.mp4",
        video_file=ContentFile(b"OLD_DAMAGED_DATA", name="broken.mp4"),
    )

    url = reverse("intelligent_tracker_api:video_gallery_archive", kwargs={"video_id": item.id})
    resp_unforced = client.post(url)
    assert resp_unforced.status_code == 200 and resp_unforced.json()["status"] == "already_archived"

    repaired_bytes = b"FRESH_VERIFIED_MP4_STREAM_CONTENT_9999"
    mock_resp = MagicMock(status_code=200, headers={"Content-Length": str(len(repaired_bytes))})
    mock_resp.iter_content.return_value = [repaired_bytes]

    with (
        override_settings(INTELLIGENT_TRACKER_ALLOWED_HOSTS=["192.168.1.150"]),
        patch("intelligent_tracker_hub.api_views.requests.get", return_value=mock_resp),
    ):
        resp_forced = client.post(f"{url}?force=true")
        assert resp_forced.status_code == 200
        data = resp_forced.json()
        assert data["status"] == "archived" and data["repaired"] is True
        assert data["size_bytes"] == len(repaired_bytes) and "sha256" in data
        item.refresh_from_db()
        assert item.video_file.read() == repaired_bytes
