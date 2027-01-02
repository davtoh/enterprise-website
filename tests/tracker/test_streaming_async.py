import asyncio
import warnings
from unittest.mock import MagicMock, patch

import pytest
from django.http import StreamingHttpResponse
from django.test import RequestFactory
from django.urls import reverse

from intelligent_tracker_hub.api.streaming import (
    generate_synthetic_mjpeg_stream,
    stream_mjpeg_gateway,
)
from intelligent_tracker_hub.api.video_streaming import (
    _build_edge_response,
    _download_remote_video,
    _file_range_iterator,
    _full_file_iterator,
    _stream_local_file,
)
from intelligent_tracker_hub.models import Camera, CameraStatus


def test_synthetic_mjpeg_stream_is_async_and_incremental():
    """StreamingHttpResponse.__aiter__ yields frames incrementally without sync warnings."""
    async def _run():
        resp = StreamingHttpResponse(
            generate_synthetic_mjpeg_stream("cam-async-1", name="Async Cam", fps=30, max_frames=2),
            content_type="multipart/x-mixed-replace; boundary=frame",
        )
        assert resp.is_async is True
        chunks = []
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            async for chunk in resp:
                chunks.append(chunk)
        assert len(chunks) == 2
        assert all(b"--frame\r\n" in c and b"\xff\xd8" in c for c in chunks)
        assert not [w for w in caught if "synchronous iterators" in str(w.message)]

    asyncio.run(_run())


def test_synthetic_mjpeg_stream_cancels_cleanly_during_sleep():
    """Infinite synthetic stream stops cleanly on aclose() without hanging."""
    async def _run():
        gen = generate_synthetic_mjpeg_stream("cam-cancel", fps=15, max_frames=None)
        first = await gen.__anext__()
        assert b"--frame\r\n" in first
        await gen.aclose()

    asyncio.run(_run())


def test_stream_mjpeg_gateway_incremental_and_closes_on_disconnect():
    """Edge MJPEG proxy yields chunks before upstream finishes and closes response on aclose()."""
    produced = []

    def _chunk_source():
        produced.append(1)
        yield b"--frame\r\nCHUNK-1"
        produced.append(2)
        yield b"--frame\r\nCHUNK-2"

    mock_resp = MagicMock(status_code=200)
    mock_resp.iter_content.return_value = _chunk_source()

    async def _run():
        with patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=mock_resp):
            gen = stream_mjpeg_gateway("http://edge.example.invalid/live.mjpeg", "cam-edge-1", fps=15)
            first = await gen.__anext__()
            assert first == b"--frame\r\nCHUNK-1"
            assert produced == [1]  # Incremental: second chunk not pulled yet
            await gen.aclose()

    asyncio.run(_run())
    mock_resp.close.assert_called_once()


def test_stream_mjpeg_gateway_cancels_without_synthetic_fallback():
    """CancelledError inside gateway does not fall back to synthetic frames."""
    mock_resp = MagicMock(status_code=200)

    def _blocking_chunks():
        yield b"--frame\r\nFIRST"
        yield b"--frame\r\nSECOND"

    mock_resp.iter_content.return_value = _blocking_chunks()

    async def _run():
        with patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=mock_resp):
            resp = StreamingHttpResponse(
                stream_mjpeg_gateway("http://edge.example.invalid/live.mjpeg", "cam-edge-2", fps=15),
                content_type="multipart/x-mixed-replace; boundary=frame",
            )
            assert resp.is_async is True
            aiter_resp = resp.__aiter__()
            first = await aiter_resp.__anext__()
            assert first == b"--frame\r\nFIRST"
            await aiter_resp.aclose()

    asyncio.run(_run())
    mock_resp.close.assert_called_once()


@pytest.mark.django_db
def test_live_telemetry_closes_upstream_response(client, auth_user):
    """LiveTelemetryStreamApiView closes upstream requests.Response on 200 and non-200."""
    client.force_login(auth_user)
    Camera.objects.create(
        camera_id="cam-telem-close",
        name="Telem Close Cam",
        stream_url="http://edge.example.invalid/live/cam-telem-close/",
        status=CameraStatus.ONLINE,
    )
    url = reverse("intelligent_tracker_api:camera_telemetry_live", kwargs={"camera_id": "cam-telem-close"})

    mock_ok = MagicMock(status_code=200)
    mock_ok.json.return_value = {"fps": 24, "active_tracks": []}
    with patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=mock_ok):
        assert client.get(url).status_code == 200
    mock_ok.close.assert_called_once()

    mock_err = MagicMock(status_code=503)
    with patch("intelligent_tracker_hub.api.streaming.requests.get", return_value=mock_err):
        assert client.get(url).status_code == 200
    mock_err.close.assert_called_once()


def test_local_file_async_iterators_stream_without_materialization(tmp_path):
    """_file_range_iterator and _full_file_iterator stream asynchronously via __aiter__."""
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    sample = tmp_path / "clip.mp4"
    sample.write_bytes(payload)

    async def _run():
        full_resp = StreamingHttpResponse(_full_file_iterator(str(sample), chunk_size=8))
        assert full_resp.is_async is True
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            full_chunks = [chunk async for chunk in full_resp]
        assert full_chunks == [payload[i : i + 8] for i in range(0, len(payload), 8)]
        assert not [w for w in caught if "synchronous iterators" in str(w.message)]

        range_resp = StreamingHttpResponse(_file_range_iterator(str(sample), offset=5, length=11, chunk_size=4))
        assert range_resp.is_async is True
        range_chunks = [chunk async for chunk in range_resp]
        assert b"".join(range_chunks) == b"56789ABCDEF"
        assert len(range_chunks) == 3

    asyncio.run(_run())


@pytest.mark.parametrize(
    "range_header",
    [
        "bytes=10-5",      # start > end
        "bytes=36-",       # start == file_size
        "bytes=999-1000",  # start > file_size
        "bytes=abc-def",   # malformed
    ],
)
def test_stream_local_file_invalid_range_returns_416(tmp_path, range_header):
    """Invalid byte ranges return HTTP 416 Range Not Satisfiable."""
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    sample = tmp_path / "clip.mp4"
    sample.write_bytes(payload)

    req = RequestFactory().get("/stream/", HTTP_RANGE=range_header)
    resp = _stream_local_file(req, str(sample), len(payload))
    assert resp.status_code == 416
    assert resp["Content-Range"] == f"bytes */{len(payload)}"
    assert resp["Accept-Ranges"] == "bytes"


def test_stream_local_file_clamps_end_beyond_file_size(tmp_path):
    """Valid start with end >= file_size clamps to file_size - 1 and returns 206."""
    payload = b"0123456789"
    sample = tmp_path / "small.mp4"
    sample.write_bytes(payload)

    req = RequestFactory().get("/stream/", HTTP_RANGE="bytes=5-999")
    resp = _stream_local_file(req, str(sample), len(payload))
    assert resp.status_code == 206
    assert resp["Content-Range"] == "bytes 5-9/10"
    assert resp["Content-Length"] == "5"

    async def _collect():
        return b"".join([chunk async for chunk in resp])

    assert asyncio.run(_collect()) == b"56789"


def test_edge_stream_generator_is_async_incremental_and_closes():
    """_build_edge_response yields chunks incrementally and closes upstream on aclose()."""
    produced = []

    def _edge_chunks():
        produced.append("a")
        yield b"EDGE_A"
        produced.append("b")
        yield b"EDGE_B"

    mock_resp = MagicMock(status_code=206, headers={"Content-Type": "video/mp4", "Content-Range": "bytes 0-11/20"})
    mock_resp.iter_content.return_value = _edge_chunks()

    async def _run():
        resp = _build_edge_response(mock_resp, is_corruption_fallback=False)
        assert resp.is_async is True
        aiter_resp = resp.__aiter__()
        first = await aiter_resp.__anext__()
        assert first == b"EDGE_A"
        assert produced == ["a"]
        await aiter_resp.aclose()

    asyncio.run(_run())
    mock_resp.close.assert_called_once()


def test_download_remote_video_enforces_size_caps_and_closes(monkeypatch):
    """_download_remote_video rejects oversized Content-Length or streamed bytes with 413 and closes."""
    # Case 1: Declared Content-Length exceeds cap
    mock_declared = MagicMock(status_code=200, headers={"Content-Length": "500"})
    mock_declared.iter_content.return_value = [b"X" * 500]
    with patch("intelligent_tracker_hub.api.video_streaming.requests.get", return_value=mock_declared):
        content, err = _download_remote_video("http://edge.example.invalid/big.mp4", max_bytes=100)
    assert content is None
    assert err.status_code == 413
    mock_declared.close.assert_called_once()

    # Case 2: Streamed bytes exceed env-configured cap without Content-Length
    monkeypatch.setenv("TRACKER_MAX_VIDEO_ARCHIVE_BYTES", "50")
    mock_streamed = MagicMock(status_code=200, headers={})
    mock_streamed.iter_content.return_value = [b"A" * 30, b"B" * 30, b"C" * 30]
    with patch("intelligent_tracker_hub.api.video_streaming.requests.get", return_value=mock_streamed):
        content, err = _download_remote_video("http://edge.example.invalid/sneaky.mp4")
    assert content is None
    assert err.status_code == 413
    mock_streamed.close.assert_called_once()

    # Case 3: Valid payload within cap succeeds and closes
    monkeypatch.setenv("TRACKER_MAX_VIDEO_ARCHIVE_BYTES", "100")
    mock_ok = MagicMock(status_code=200, headers={"Content-Length": "24"})
    mock_ok.iter_content.return_value = [b"0123456789AB", b"CDEFGHIJKLMN"]
    with patch("intelligent_tracker_hub.api.video_streaming.requests.get", return_value=mock_ok):
        content, err = _download_remote_video("http://edge.example.invalid/ok.mp4")
    assert err is None
    assert content == b"0123456789ABCDEFGHIJKLMN"
    mock_ok.close.assert_called_once()
