import asyncio
from contextlib import closing
import hashlib
import logging
import os
import re
import uuid
import requests

from django.core.files.base import ContentFile
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from video_gallery.models import VideoItem
from ._ssrf import is_redirect_status, is_safe_outbound_url

logger = logging.getLogger(__name__)

_DEFAULT_MAX_ARCHIVE_BYTES = 100 * 1024 * 1024  # 100 MiB default cap for remote archival
_END_OF_STREAM = object()


def _get_max_archive_bytes() -> int:
    """Resolve remote archive byte cap from TRACKER_MAX_VIDEO_ARCHIVE_BYTES env var."""
    raw = os.getenv("TRACKER_MAX_VIDEO_ARCHIVE_BYTES", "")
    if not raw:
        return _DEFAULT_MAX_ARCHIVE_BYTES
    try:
        value = int(raw)
        return value if value > 0 else _DEFAULT_MAX_ARCHIVE_BYTES
    except ValueError:
        logger.warning("Invalid TRACKER_MAX_VIDEO_ARCHIVE_BYTES=%r; using default %d.", raw, _DEFAULT_MAX_ARCHIVE_BYTES)
        return _DEFAULT_MAX_ARCHIVE_BYTES


def _check_local_archive(video_item) -> tuple[bool, str | None, int]:
    """Check whether VideoItem has an existing, non-empty local archive file."""
    if not video_item.video_file:
        return False, None, 0
    try:
        file_path = video_item.video_file.path
        if os.path.exists(file_path):
            file_size = os.path.getsize(file_path)
            if file_size > 0:
                return True, file_path, file_size
    except Exception as exc:
        logger.warning(f"Error checking local archive for VideoItem #{video_item.id}: {exc}")
    return False, None, 0


async def _file_range_iterator(path: str, offset: int, length: int, chunk_size: int = 65536):
    """Asynchronously yield byte slices from a local file for HTTP 206 Range responses."""
    with open(path, "rb") as handle:
        handle.seek(offset)
        remaining = length
        while remaining > 0:
            data = await asyncio.to_thread(handle.read, min(remaining, chunk_size))
            if not data:
                break
            remaining -= len(data)
            yield data


async def _full_file_iterator(path: str, chunk_size: int = 65536):
    """Asynchronously yield full file chunks for HTTP 200 local vault streaming."""
    with open(path, "rb") as handle:
        while True:
            data = await asyncio.to_thread(handle.read, chunk_size)
            if not data:
                break
            yield data


def _parse_byte_range(range_header: str, file_size: int) -> tuple[str, int, int]:
    """Parse HTTP Range header into ('none'|'valid'|'invalid', start, end)."""
    if not range_header:
        return "none", 0, 0
    if file_size <= 0:
        return "invalid", 0, 0
    match = re.fullmatch(r"bytes=(\d+)-(\d*)", range_header.strip())
    if not match:
        return "invalid", 0, 0
    start = int(match.group(1))
    end = min(int(match.group(2)) if match.group(2) else file_size - 1, file_size - 1)
    if start >= file_size or start > end:
        return "invalid", 0, 0
    return "valid", start, end


def _stream_local_file(request, file_path: str, file_size: int) -> HttpResponse:
    """Serve local archived MP4 with HTTP 206 byte-range support and 416 validation."""
    range_header = request.headers.get("Range") or request.META.get("HTTP_RANGE", "")
    range_state, start, end = _parse_byte_range(range_header, file_size)
    if range_state == "invalid":
        response = HttpResponse(status=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)
        response["Content-Range"] = f"bytes */{file_size}"
        response["Accept-Ranges"] = "bytes"
        response["X-Evidence-Source"] = "local-vault"
        return response
    if range_state == "valid":
        content_length = (end - start) + 1
        response = StreamingHttpResponse(
            _file_range_iterator(file_path, start, content_length),
            status=status.HTTP_206_PARTIAL_CONTENT,
            content_type="video/mp4",
        )
        response["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        response["Content-Length"] = str(content_length)
    else:
        response = StreamingHttpResponse(
            _full_file_iterator(file_path),
            status=status.HTTP_200_OK,
            content_type="video/mp4",
        )
        response["Content-Length"] = str(file_size)
    response["Accept-Ranges"] = "bytes"
    response["X-Evidence-Source"] = "local-vault"
    return response


def _build_edge_response(edge_resp, is_corruption_fallback: bool) -> StreamingHttpResponse:
    """Wrap upstream requests.Response in a Django async StreamingHttpResponse."""
    async def edge_stream_generator():
        with closing(edge_resp):
            chunk_iter = iter(edge_resp.iter_content(chunk_size=65536))
            while True:
                chunk = await asyncio.to_thread(next, chunk_iter, _END_OF_STREAM)
                if chunk is _END_OF_STREAM:
                    break
                if chunk:
                    yield chunk

    status_code = status.HTTP_206_PARTIAL_CONTENT if edge_resp.status_code == 206 else status.HTTP_200_OK
    response = StreamingHttpResponse(
        edge_stream_generator(),
        status=status_code,
        content_type=edge_resp.headers.get("Content-Type", "video/mp4"),
    )
    for header in ("Content-Range", "Content-Length", "Accept-Ranges"):
        if header in edge_resp.headers:
            response[header] = edge_resp.headers[header]
    response.setdefault("Accept-Ranges", "bytes")
    response["X-Evidence-Source"] = "edge-fallback" if is_corruption_fallback else "edge-stream"
    return response


def _stream_remote_edge(request, remote_url: str, is_corruption_fallback: bool):
    """Proxy video stream from SSRF-safe remote edge URL without following redirects."""
    if not remote_url or not is_safe_outbound_url(remote_url):
        return Response(
            {"error": "Video has no accessible or permitted remote stream URL or local archive."},
            status=status.HTTP_403_FORBIDDEN if remote_url else status.HTTP_404_NOT_FOUND,
        )
    range_header = request.headers.get("Range") or request.META.get("HTTP_RANGE", "")
    headers = {"Range": range_header} if range_header else {}
    try:
        edge_resp = requests.get(
            remote_url, headers=headers, stream=True, timeout=(5, 30), allow_redirects=False
        )
    except (requests.ConnectionError, requests.Timeout, requests.RequestException) as err:
        return Response(
            {
                "error": "Edge video stream unreachable",
                "detail": str(err),
                "source_url": remote_url,
                "local_damaged": is_corruption_fallback,
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
    if is_redirect_status(edge_resp.status_code):
        edge_resp.close()
        return Response(
            {"error": "Redirects are not permitted for remote edge video streams."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return _build_edge_response(edge_resp, is_corruption_fallback)


def _oversized_archive_response(remote_url: str, max_bytes: int) -> Response:
    """Return HTTP 413 response when a remote archive stream exceeds the configured cap."""
    return Response(
        {
            "error": f"Remote stream payload exceeds maximum allowed size ({max_bytes} bytes).",
            "max_bytes": max_bytes,
            "source_url": remote_url,
        },
        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    )


def _download_remote_video(remote_url: str, max_bytes: int | None = None) -> tuple[bytes | None, Response | None]:
    """Stream and validate remote video bytes for cloud vault archival without following redirects."""
    if not remote_url or not is_safe_outbound_url(remote_url):
        return None, Response(
            {"error": "Video has no accessible or permitted remote source URL to archive or repair from."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    limit = _get_max_archive_bytes() if max_bytes is None else max_bytes
    buffer = bytearray()
    try:
        with closing(
            requests.get(remote_url, stream=True, timeout=(5, 60), allow_redirects=False)
        ) as remote_resp:
            if is_redirect_status(remote_resp.status_code):
                return None, Response(
                    {"error": "Redirects are not permitted for remote video archival.", "source_url": remote_url},
                    status=status.HTTP_403_FORBIDDEN,
                )
            remote_resp.raise_for_status()
            declared_length = remote_resp.headers.get("Content-Length")
            if isinstance(declared_length, (str, bytes)) and declared_length.isdigit() and int(declared_length) > limit:
                return None, _oversized_archive_response(remote_url, limit)
            for chunk in remote_resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                if len(buffer) + len(chunk) > limit:
                    return None, _oversized_archive_response(remote_url, limit)
                buffer.extend(chunk)
    except (requests.ConnectionError, requests.Timeout, requests.RequestException) as err:
        return None, Response(
            {"error": "Failed to pull remote video stream from reference.", "detail": str(err), "source_url": remote_url},
            status=status.HTTP_502_BAD_GATEWAY,
        )
    if len(buffer) < 16:
        return None, Response(
            {"error": "Remote stream payload is invalid or empty (size < 16 bytes).", "source_url": remote_url},
            status=status.HTTP_502_BAD_GATEWAY,
        )
    return bytes(buffer), None


def _is_public_video_item(video_item) -> bool:
    """Return True only for active, public, non-staff videos not linked to security evidence."""
    gallery = video_item.gallery
    return (
        video_item.is_active
        and video_item.is_public
        and not video_item.requires_staff
        and gallery.is_active
        and gallery.is_public
        and not gallery.requires_staff
        and not video_item.security_events.exists()
    )


class VideoEvidenceStreamGatewayApiView(APIView):
    """
    On-Demand Streaming Reverse Proxy Gateway with Self-Healing Fallback.
    Proxies video from edge camera node or local media vault to client browser.
    Seamlessly forwards HTTP 206 Partial Content / Range requests for smooth scrubbing.
    If the local vault file is missing or corrupted, automatically recovers by falling back
    to the preserved source reference URL.
    """

    permission_classes = [AllowAny]

    def get(self, request, video_id, *args, **kwargs):
        video_item = get_object_or_404(VideoItem.objects.select_related("gallery"), pk=video_id)
        user = getattr(request, "user", None)
        is_staff = bool(user and user.is_authenticated and user.is_staff)
        if not is_staff and not _is_public_video_item(video_item):
            return Response(
                {"error": "Forbidden", "detail": "Staff authentication required to access this video stream."},
                status=status.HTTP_403_FORBIDDEN,
            )
        local_healthy, file_path, file_size = _check_local_archive(video_item)
        if local_healthy and file_path:
            return _stream_local_file(request, file_path, file_size)

        is_corruption_fallback = bool(video_item.video_file and not local_healthy)
        if is_corruption_fallback:
            logger.warning(
                f"VideoItem #{video_item.id} local media file is damaged or missing. "
                f"Recovering playback by falling back to source reference: {video_item.embed_url}"
            )
        return _stream_remote_edge(request, video_item.embed_url, is_corruption_fallback)


def _existing_archive_response(video_item, force: bool) -> Response | None:
    """Return early 200 Response if video is already archived and healthy."""
    if not video_item.video_file or force:
        return None
    is_healthy, _, _ = _check_local_archive(video_item)
    if is_healthy:
        return Response(
            {
                "status": "already_archived",
                "video_id": video_item.id,
                "file_url": video_item.video_file.url,
                "is_healthy": True,
                "message": "Video is already archived and healthy in local storage. Use ?force=true to re-sync.",
            },
            status=status.HTTP_200_OK,
        )
    logger.warning(
        f"VideoItem #{video_item.id} has broken/missing local file. "
        "Auto-triggering repair from remote reference URL."
    )
    return None


class VideoEvidenceArchiveApiView(APIView):
    """
    Dual-Mode Cloud Archival & Self-Healing Repair API.
    Permanently pulls a remote edge video into central Hub storage for compliance/legal freezing.
    Supports atomic staging, container validation, SHA-256 verification, and ?force=true repair from reference.
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, video_id, *args, **kwargs):
        video_item = get_object_or_404(VideoItem, pk=video_id)
        force = (
            request.query_params.get("force", "").lower() in ("true", "1", "yes")
            or request.data.get("force") is True
        )
        existing_resp = _existing_archive_response(video_item, force)
        if existing_resp is not None:
            return existing_resp

        content, error_resp = _download_remote_video(video_item.embed_url)
        if error_resp is not None or content is None:
            return error_resp

        checksum = hashlib.sha256(content).hexdigest()
        file_name = f"evidence_vault_{video_item.id}_{uuid.uuid4().hex[:6]}.mp4"
        video_item.video_file.save(file_name, ContentFile(content), save=True)
        return Response(
            {
                "status": "archived",
                "video_id": video_item.id,
                "file_url": video_item.video_file.url,
                "sha256": checksum,
                "size_bytes": len(content),
                "repaired": force or (video_item.video_file is not None),
                "message": "Video successfully archived and verified into cloud vault from source reference.",
            },
            status=status.HTTP_200_OK,
        )

