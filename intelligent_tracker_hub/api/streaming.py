import asyncio
from contextlib import closing
import io
import logging
import math

import requests
from PIL import Image, ImageDraw

from django.http import StreamingHttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Camera
from ._telemetry import (
    build_edge_telemetry_url,
    build_synthetic_telemetry,
    is_remote_edge_url,
    normalize_edge_telemetry,
    resolve_camera_stream_url,
)

logger = logging.getLogger(__name__)

_EDGE_TELEMETRY_TIMEOUT = 1.5
_MAX_PROXY_FRAMES = 600

__all__ = [
    "generate_synthetic_mjpeg_stream",
    "stream_mjpeg_gateway",
    "LiveStreamProxyApiView",
    "LiveTelemetryStreamApiView",
]


def _draw_mjpeg_chrome(draw, camera_label: str, camera_id: str, now_str: str, frame_idx: int, fps: int) -> None:
    """Render grid, header recording bar, and footer telemetry onto a synthetic frame."""
    for y_line in range(60, 360, 60):
        draw.line([(0, y_line), (640, y_line)], fill=(28, 35, 45), width=1)
    for x_line in range(80, 640, 80):
        draw.line([(x_line, 0), (x_line, 360)], fill=(28, 35, 45), width=1)

    draw.rectangle([(0, 0), (640, 28)], fill=(12, 15, 20))
    dot_color = (239, 68, 68) if (frame_idx % 20 < 10) else (120, 20, 20)
    draw.ellipse([(12, 9), (22, 19)], fill=dot_color)
    draw.text((28, 8), f"REC [LIVE]  |  {camera_label.upper()} ({camera_id})", fill=(240, 240, 240))
    draw.text((450, 8), f"{now_str} UTC", fill=(52, 211, 153))

    draw.rectangle([(0, 336), (640, 360)], fill=(12, 15, 20))
    draw.text(
        (12, 340),
        f"FPS: {fps}  |  RES: 1920x1080  |  EDGE INFERENCE: YOLOv11s-Pose + OSNet  |  SIMULATED STREAM",
        fill=(156, 163, 175),
    )


def _draw_mjpeg_target(draw, frame_idx: int) -> None:
    """Render animated synthetic tracked bounding box on a frame."""
    t = frame_idx * 0.08
    center_x = int(320 + 160 * math.sin(t))
    center_y = int(180 + 70 * math.cos(t * 0.7))
    w, h = 90, 140
    box_left = max(20, min(530, center_x - w // 2))
    box_top = max(40, min(180, center_y - h // 2))
    draw.rectangle([box_left, box_top, box_left + w, box_top + h], outline=(16, 185, 129), width=2)
    draw.rectangle([(box_left, box_top - 16), (box_left + 88, box_top)], fill=(16, 185, 129))
    draw.text((box_left + 4, box_top - 14), "TRACK-42 [STAFF]", fill=(12, 15, 20))


def _encode_mjpeg_chunk(img: Image.Image) -> bytes:
    """Encode a PIL image as a multipart MJPEG frame boundary chunk."""
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75)
    jpeg_bytes = buf.getvalue()
    return (
        b"--frame\r\n"
        b"Content-Type: image/jpeg\r\n"
        b"Content-Length: "
        + str(len(jpeg_bytes)).encode("ascii")
        + b"\r\n\r\n"
        + jpeg_bytes
        + b"\r\n"
    )


def _render_synthetic_frame(camera_label: str, camera_id: str, now_str: str, frame_idx: int, fps: int) -> bytes:
    """Render and JPEG-encode a single synthetic MJPEG frame."""
    img = Image.new("RGB", (640, 360), color=(18, 22, 28))
    draw = ImageDraw.Draw(img)
    _draw_mjpeg_chrome(draw, camera_label, camera_id, now_str, frame_idx, fps)
    _draw_mjpeg_target(draw, frame_idx)
    return _encode_mjpeg_chunk(img)


async def generate_synthetic_mjpeg_stream(
    camera_id: str, name: str = "", fps: int = 15, max_frames: int = None
):
    """Asynchronously generate a synthetic MJPEG stream with animated tracks for testing and fallback."""
    frame_idx = 0
    camera_label = name or camera_id
    delay = 1.0 / max(1, min(fps, 30))

    try:
        while max_frames is None or frame_idx < max_frames:
            now_str = timezone.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-4]
            chunk = await asyncio.to_thread(
                _render_synthetic_frame, camera_label, camera_id, now_str, frame_idx, fps
            )
            yield chunk
            frame_idx += 1
            if max_frames is None:
                await asyncio.sleep(delay)
    except (asyncio.CancelledError, GeneratorExit):
        return


_END_OF_STREAM = object()


def _open_edge_stream(stream_url: str):
    """Open a streaming HTTP GET connection to an edge MJPEG endpoint without following redirects."""
    return requests.get(stream_url, stream=True, timeout=3, allow_redirects=False)


async def _yield_upstream_mjpeg(response, max_frames: int = None):
    """Asynchronously yield non-empty chunks from a context-managed upstream response."""
    frame_count = 0
    chunk_iter = iter(response.iter_content(chunk_size=4096))
    while max_frames is None or frame_count < max_frames:
        chunk = await asyncio.to_thread(next, chunk_iter, _END_OF_STREAM)
        if chunk is _END_OF_STREAM:
            break
        if chunk:
            yield chunk
            frame_count += 1


async def stream_mjpeg_gateway(
    stream_url: str,
    camera_id: str,
    name: str = "",
    fps: int = 15,
    max_frames: int = None,
):
    """Asynchronously proxy an edge MJPEG stream, falling back to synthetic frames if unreachable."""
    if not is_remote_edge_url(stream_url):
        async for chunk in generate_synthetic_mjpeg_stream(camera_id, name, fps, max_frames):
            yield chunk
        return

    try:
        response = await asyncio.to_thread(_open_edge_stream, stream_url)
        with closing(response):
            if response.status_code == 200:
                async for chunk in _yield_upstream_mjpeg(response, max_frames):
                    yield chunk
                return
    except (asyncio.CancelledError, GeneratorExit):
        raise
    except Exception as e:
        logger.warning(
            "Failed to connect to edge stream %s for camera %s: %s. Falling back to synthetic stream.",
            stream_url,
            camera_id,
            e,
        )

    async for chunk in generate_synthetic_mjpeg_stream(camera_id, name, fps, max_frames):
        yield chunk


def _fetch_edge_camera_telemetry(camera: Camera | None, now, stream_url: str | None = None) -> dict | None:
    """Poll upstream edge GET /api/cameras/<camera_id>/telemetry; return None on failure."""
    telemetry_url = build_edge_telemetry_url(camera, stream_url=stream_url)
    if not telemetry_url:
        return None
    try:
        with closing(
            requests.get(telemetry_url, timeout=_EDGE_TELEMETRY_TIMEOUT, allow_redirects=False)
        ) as response:
            if response.status_code != 200:
                logger.warning("Edge telemetry %s returned HTTP %s.", telemetry_url, response.status_code)
                return None
            payload = response.json()
            if not isinstance(payload, dict):
                return None
            return normalize_edge_telemetry(payload, camera, now)
    except Exception as exc:
        logger.warning("Edge telemetry fetch failed for %s (%s): %s.", camera.camera_id, telemetry_url, exc)
        return None


def _determine_fallback_reason(camera: Camera | None, mock_requested: bool, stream_url: str) -> str:
    """Classify why telemetry fell back to synthetic output for HUD reporting."""
    if mock_requested:
        return "mock-param"
    if camera and (camera.stream_url or "").strip() and not stream_url:
        return "blocked-url"
    if not is_remote_edge_url(stream_url):
        return "unconfigured"
    return "edge-unreachable"


def _parse_max_frames(request) -> int | None:
    """Parse and bound optional single_frame / frames query parameters."""
    if request.GET.get("single_frame") == "1":
        return 1
    raw_frames = request.GET.get("frames")
    if not raw_frames:
        return None
    try:
        return max(1, min(_MAX_PROXY_FRAMES, int(raw_frames)))
    except ValueError:
        return None


class LiveStreamProxyApiView(APIView):
    """Live Stream Reverse Proxy Gateway for multipart MJPEG streams with synthetic fallback."""

    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, camera_id: str, *args, **kwargs):
        camera = Camera.objects.filter(camera_id=camera_id, is_active=True).first()
        camera_name = camera.name if camera else camera_id
        stream_url = "" if request.GET.get("mock") else resolve_camera_stream_url(camera)
        fps = camera.fps if camera else 15
        max_frames = _parse_max_frames(request)

        stream_gen = stream_mjpeg_gateway(
            stream_url=stream_url,
            camera_id=camera_id,
            name=camera_name,
            fps=fps,
            max_frames=max_frames,
        )
        response = StreamingHttpResponse(stream_gen, content_type="multipart/x-mixed-replace; boundary=frame")
        response["Cache-Control"] = "no-cache, private"
        response["Pragma"] = "no-cache"
        response["X-Camera-ID"] = camera_id
        response["X-Stream-Source"] = "edge-proxy" if is_remote_edge_url(stream_url) else "synthetic-mock"
        return response


class LiveTelemetryStreamApiView(APIView):
    """Real-time Camera Telemetry API proxying edge nodes with synthetic fallback."""

    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, camera_id: str, *args, **kwargs):
        camera = Camera.objects.filter(camera_id=camera_id, is_active=True).first()
        now = timezone.now()
        mock_requested = bool(request.GET.get("mock"))
        stream_url = "" if mock_requested else resolve_camera_stream_url(camera)
        data = (
            _fetch_edge_camera_telemetry(camera, now, stream_url=stream_url)
            if is_remote_edge_url(stream_url)
            else None
        )
        fallback_reason = None
        if data is None:
            fallback_reason = _determine_fallback_reason(camera, mock_requested, stream_url)
            data = build_synthetic_telemetry(camera, camera_id, now, fallback_reason=fallback_reason)
        response = Response(data, status=status.HTTP_200_OK)
        response["X-Stream-Source"] = data.get("source", "synthetic-mock")
        if fallback_reason:
            response["X-Stream-Fallback"] = fallback_reason
        return response
