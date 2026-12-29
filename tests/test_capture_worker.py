"""Tests for backend.pipeline.capture — pure RTSP capture worker."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from backend.pipeline.broker import FrameBroker
from backend.pipeline.capture import CaptureWorker


# ─── publica frames en el broker con seq creciente desde 0 ──────────────────
def test_publishes_frames_to_broker(mock_video_capture):
    broker = FrameBroker()
    sub = broker.subscribe("test")
    worker = CaptureWorker("cam1", "rtsp://fake", broker)
    worker.start()

    last_seq = -1
    deadline = time.time() + 1.0
    seen = 0
    while time.time() < deadline and seen < 3:
        f = sub.get(timeout=0.2)
        if f is not None:
            assert f.seq > last_seq
            last_seq = f.seq
            seen += 1
    worker.stop()
    assert seen >= 1
    assert last_seq >= 0


# ─── el Frame lleva timestamps y camera_id correctos ─────────────────────────
def test_frame_carries_timestamps(mock_video_capture):
    broker = FrameBroker()
    sub = broker.subscribe("test")
    worker = CaptureWorker("cam1", "rtsp://fake", broker)
    worker.start()
    f = sub.get(timeout=1)
    worker.stop()

    assert f is not None
    assert f.captured_at > 0
    assert isinstance(f.wall_clock, datetime)
    assert f.camera_id == "cam1"


# ─── reescala a process_size cuando se especifica ────────────────────────────
def test_resizes_to_process_size(mock_video_capture):
    broker = FrameBroker()
    sub = broker.subscribe("test")
    worker = CaptureWorker("cam1", "rtsp://fake", broker, process_size=(640, 360))
    worker.start()
    f = sub.get(timeout=1)
    worker.stop()

    assert f is not None
    assert f.image.shape[:2] == (360, 640)


# ─── sin process_size, conserva la resolucion nativa ─────────────────────────
def test_no_resize_when_process_size_none(mock_video_capture, fake_frame):
    broker = FrameBroker()
    sub = broker.subscribe("test")
    worker = CaptureWorker("cam1", "rtsp://fake", broker, process_size=None)
    worker.start()
    f = sub.get(timeout=1)
    worker.stop()

    assert f is not None
    assert f.image.shape[:2] == fake_frame.shape[:2]


# ─── reconecta tras fallos de lectura ────────────────────────────────────────
def test_reconnects_on_read_failure(mock_video_capture):
    good_frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    cap = mock_video_capture._mock_cap
    calls = {"n": 0}

    def _read_side_effect():
        calls["n"] += 1
        if calls["n"] <= 2:
            return (False, None)
        return (True, good_frame.copy())

    cap.read.side_effect = _read_side_effect

    broker = FrameBroker()
    broker.subscribe("test")
    worker = CaptureWorker("cam1", "rtsp://fake", broker)
    # El primer backoff es real (1s) — se espera con margen via polling.
    worker.start()
    deadline = time.time() + 5.0
    while time.time() < deadline and worker.health.reconnects < 1:
        time.sleep(0.05)
    worker.stop()

    assert mock_video_capture.call_count >= 2
    assert worker.health.reconnects >= 1


# ─── backoff exponencial 1s -> 30s ────────────────────────────────────────────
def test_backoff_is_exponential(mock_video_capture):
    cap = mock_video_capture._mock_cap
    cap.isOpened.return_value = False  # fuerza reconexion continua

    broker = FrameBroker()
    worker = CaptureWorker("cam1", "rtsp://fake", broker)
    delays: list[float] = []

    def _fake_wait(secs):
        delays.append(secs)
        if len(delays) >= 5:
            worker._running = False
        return False

    with patch.object(worker._wake, "wait", side_effect=_fake_wait):
        worker._running = True
        worker._cap = worker._create_capture()
        worker._reconnect()

    assert delays[:5] == [1.0, 2.0, 4.0, 8.0, 16.0]


# ─── stop() libera captura e hilo ────────────────────────────────────────────
def test_stop_releases_capture_and_thread(mock_video_capture):
    broker = FrameBroker()
    worker = CaptureWorker("cam1", "rtsp://fake", broker)
    worker.start()
    time.sleep(0.1)
    worker.stop()

    cap = mock_video_capture._mock_cap
    assert cap.release.called
    assert not worker._thread.is_alive()


# ─── plazos cortos de FFmpeg: sin ellos cada intento bloquea 30 s ────────────
def test_capture_opens_with_ffmpeg_timeouts(mock_video_capture):
    CaptureWorker("cam1", "rtsp://fake", FrameBroker())._create_capture()
    params = mock_video_capture.call_args.args[2]
    options = dict(zip(params[::2], params[1::2]))
    assert options[cv2.CAP_PROP_OPEN_TIMEOUT_MSEC] <= 10_000
    assert options[cv2.CAP_PROP_READ_TIMEOUT_MSEC] <= 10_000


# ─── stop() no espera a que venza el backoff ─────────────────────────────────
def test_stop_interrupts_reconnect_backoff(mock_video_capture):
    mock_video_capture._mock_cap.isOpened.return_value = False
    worker = CaptureWorker("cam1", "rtsp://fake", FrameBroker())
    worker.start()
    time.sleep(1.2)          # ya en la segunda espera, de 2 s
    t0 = time.monotonic()
    worker.stop()
    assert time.monotonic() - t0 < 0.8
    assert not worker.is_alive()


# ─── stop() no libera el VideoCapture mientras el hilo sigue leyendo ─────────
def test_stop_does_not_release_during_blocked_read(mock_video_capture):
    cap = mock_video_capture._mock_cap
    unblock, reading = threading.Event(), threading.Event()

    def _blocked_read():
        reading.set()
        unblock.wait(5)
        return (False, None)

    cap.read.side_effect = _blocked_read
    worker = CaptureWorker("cam1", "rtsp://fake", FrameBroker())
    worker.start()
    assert reading.wait(2)
    worker.stop(timeout=0.1)
    assert not cap.release.called
    unblock.set()
    worker._thread.join(2)
    assert cap.release.called


# ─── sin fugas de hilos tras ciclos start/stop ───────────────────────────────
def test_no_thread_leak(mock_video_capture):
    baseline = threading.active_count()
    broker = FrameBroker()
    for _ in range(10):
        worker = CaptureWorker("cam1", "rtsp://fake", broker)
        worker.start()
        time.sleep(0.02)
        worker.stop()
    time.sleep(0.1)
    assert threading.active_count() <= baseline + 1


# ─── health reporta fps y edad del ultimo frame ──────────────────────────────
def test_health_reports_fps_and_age(mock_video_capture):
    broker = FrameBroker()
    worker = CaptureWorker("cam1", "rtsp://fake", broker)
    worker.start()
    time.sleep(0.3)
    health = worker.health
    worker.stop()

    assert health.connected is True
    assert health.fps > 0
    assert health.last_frame_age_s < 1.0


# ─── test de arquitectura: CaptureWorker no referencia IA ────────────────────
def test_capture_worker_is_pure():
    src = Path("backend/pipeline/capture.py").read_text(encoding="utf-8").lower()
    for forbidden in ("yolo", "detector", "recogn", "zone", "heatmap", "tracker"):
        assert forbidden not in src, f"CaptureWorker no debe referenciar '{forbidden}'"
