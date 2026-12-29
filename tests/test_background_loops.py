"""Bucles de fondo y apagado de main.py: vigilancia por camara y ultimo clip."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from backend import main as main_module
from backend.pipeline.factory import SharedPipelineServices


def _pipeline(camera_id, connected=True, age=0.1):
    return SimpleNamespace(
        camera_id=camera_id, event_engine=MagicMock(),
        health=SimpleNamespace(connected=connected, last_frame_age_s=age),
    )


async def _run_watchdog(pipelines, ticks=1):
    calls = 0

    async def _sleep(_secs):
        nonlocal calls
        calls += 1
        if calls > ticks:
            raise asyncio.CancelledError

    manager = SimpleNamespace(all=lambda: pipelines)
    with patch.object(main_module, "camera_manager", manager), \
         patch.object(main_module.asyncio, "sleep", _sleep):
        with pytest.raises(asyncio.CancelledError):
            await main_module._camera_watchdog(10.0)


async def test_watchdog_covers_every_camera():
    ok, down, frozen = _pipeline("cam1"), _pipeline("cam2", connected=False), _pipeline("cam3", age=60)
    await _run_watchdog([ok, down, frozen])
    assert not ok.event_engine.camera_offline.called
    assert down.event_engine.camera_offline.called
    assert frozen.event_engine.camera_offline.called
    assert ok.event_engine.camera_recovered.called      # el latch del engine lo filtra


async def test_watchdog_survives_a_failing_camera():
    class _Broken:
        camera_id = "cam1"
        event_engine = MagicMock()

        @property
        def health(self):
            raise RuntimeError("pipeline a medio retirar")

    down = _pipeline("cam2", connected=False)
    await _run_watchdog([_Broken(), down], ticks=2)
    assert down.event_engine.camera_offline.call_count == 2


async def test_drain_clips_waits_for_the_clip_closed_at_shutdown():
    loop = asyncio.get_running_loop()
    services = SharedPipelineServices(
        settings=None, event_bus=None, latency_tracker=None, recognizer=None,
        recording_repo=None, active_classes=[], is_intrusion=lambda: False,
        on_identified=lambda *_: None, broadcast=None, loop=loop,
    )
    saved = []

    async def _persist():
        await asyncio.sleep(0.05)
        saved.append("clip")

    def _recorder_thread():
        future = asyncio.run_coroutine_threadsafe(_persist(), loop)
        services.pending_clips.add(future)
        future.add_done_callback(services.pending_clips.discard)

    thread = threading.Thread(target=_recorder_thread)
    thread.start()
    await asyncio.to_thread(thread.join)
    await services.drain_clips()
    assert saved == ["clip"]
    assert not services.pending_clips
