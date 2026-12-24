import io
import logging
import math
import time

import requests
from PIL import Image, ImageDraw

from django.http import StreamingHttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Camera
from ._telemetry import (
    build_edge_telemetry_url,
    build_synthetic_telemetry,
    is_remote_edge_url,
    normalize_edge_telemetry,
)

logger = logging.getLogger(__name__)

_EDGE_TELEMETRY_TIMEOUT = 1.5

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


def generate_synthetic_mjpeg_stream(
    camera_id: str, name: str = "", fps: int = 15, max_frames: int = None
):
    """Generate a synthetic MJPEG stream with animated tracks for testing and fallback."""
    frame_idx = 0
    camera_label = name or camera_id
    delay = 1.0 / max(1, min(fps, 30))

    while max_frames is None or frame_idx < max_frames:
        now_str = timezone.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-4]
        img = Image.new("RGB", (640, 360), color=(18, 22, 28))
        draw = ImageDraw.Draw(img)
        _draw_mjpeg_chrome(draw, camera_label, camera_id, now_str, frame_idx, fps)
        _draw_mjpeg_target(draw, frame_idx)
        yield _encode_mjpeg_chunk(img)
        frame_idx += 1
        if max_frames is None:
            time.sleep(delay)


def stream_mjpeg_gateway(
    stream_url: str,
    camera_id: str,
    name: str = "",
    fps: int = 15,
    max_frames: int = None,
):
    """Proxy an edge MJPEG stream, falling back to synthetic frames if unreachable."""
    if not is_remote_edge_url(stream_url):
        yield from generate_synthetic_mjpeg_stream(camera_id, name, fps, max_frames)
        return

    try:
        response = requests.get(stream_url, stream=True, timeout=3)
        if response.status_code == 200:
            frame_count = 0
            for chunk in response.iter_content(chunk_size=4096):
                if chunk:
                    yield chunk
                    frame_count += 1
                    if max_frames is not None and frame_count >= max_frames:
                        break
            return
    except Exception as e:
        logger.warning(
            "Failed to connect to edge stream %s for camera %s: %s. Falling back to synthetic stream.",
            stream_url,
            camera_id,
            e,
        )

    yield from generate_synthetic_mjpeg_stream(camera_id, name, fps, max_frames)


def _fetch_edge_camera_telemetry(camera: Camera | None, now) -> dict | None:
    """Poll upstream edge GET /api/cameras/<camera_id>/telemetry; return None on failure."""
    telemetry_url = build_edge_telemetry_url(camera)
    if not telemetry_url:
        return None
    try:
        response = requests.get(telemetry_url, timeout=_EDGE_TELEMETRY_TIMEOUT)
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


class LiveStreamProxyApiView(APIView):
    """Live Stream Reverse Proxy Gateway for multipart MJPEG streams with synthetic fallback."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, camera_id: str, *args, **kwargs):
        camera = Camera.objects.filter(camera_id=camera_id, is_active=True).first()
        camera_name = camera.name if camera else camera_id
        stream_url = camera.stream_url if (camera and not request.GET.get("mock")) else ""
        fps = camera.fps if camera else 15

        max_frames = 1 if request.GET.get("single_frame") == "1" else None
        if max_frames is None and request.GET.get("frames"):
            try:
                max_frames = int(request.GET.get("frames"))
            except ValueError:
                pass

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

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, camera_id: str, *args, **kwargs):
        camera = Camera.objects.filter(camera_id=camera_id, is_active=True).first()
        now = timezone.now()
        data = None if request.GET.get("mock") else _fetch_edge_camera_telemetry(camera, now)
        if data is None:
            data = build_synthetic_telemetry(camera, camera_id, now)
        return Response(data, status=status.HTTP_200_OK)
