"""Optional real media transport test. Run with the rtc.yaml overlay."""
import asyncio
import os
from contextlib import aclosing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from livekit import api, rtc

from agent import send_replies
from app.agent.session import Call
from app.speech.livekit_input import run_input
from app.speech.pipeline import VoiceInput
from app.speech.providers import build_speech
from .test_speech import config, silence, transcript


def token(identity):
    return (api.AccessToken("testroom", os.environ["RTC_TEST_SECRET"])
            .with_identity(identity)
            .with_grants(api.VideoGrants(room_join=True, room="offline",
                                         can_update_own_metadata=True))
            .to_jwt())


@pytest.mark.asyncio
async def test_microphone_track_and_private_text_reply(monkeypatch):
    caller, worker = rtc.Room(), rtc.Room()
    source = rtc.AudioSource(16000, 1)
    destination = asyncio.Queue()
    caller.register_text_stream_handler(
        "arya.response", lambda reader, sender: destination.put_nowait((sender, reader)))
    replies = asyncio.Queue()

    def report(kind, text):
        if kind in ("response", "response_end"):
            replies.put_nowait(text if kind == "response" else None)

    cfg = config(sarvam_api_key="")
    tasks = []
    try:
        async with asyncio.timeout(25):
            await caller.connect("ws://media:7880", token("caller"))
            await worker.connect("ws://media:7880", token("worker"))
            track = rtc.LocalAudioTrack.create_audio_track("mic", source)
            await caller.local_participant.publish_track(track, rtc.TrackPublishOptions(
                source=rtc.TrackSource.SOURCE_MICROPHONE, dtx=False))
            async with aclosing(build_speech(cfg)) as models, Call(None) as call:
                # Keep real RTP, decoding, endpointing, session, DB and data streams.
                stream = models.detector.stream()
                scores = iter([1.] * 16)
                monkeypatch.setattr(type(stream._model), "__call__", lambda *_: next(scores, 0.))
                monkeypatch.setattr(models.detector, "stream", lambda: stream)
                monkeypatch.setattr(models.fallback, "recognize",
                                    AsyncMock(return_value=transcript("Hello")))
                pipeline = VoiceInput(call, models, cfg, report)
                tasks.append(asyncio.create_task(run_input(pipeline, worker, "caller")))
                tasks.append(asyncio.create_task(send_replies(
                    SimpleNamespace(room=worker), "caller", replies)))
                for _ in range(160):
                    await source.capture_frame(silence(320))
                sender, reader = await destination.get()
                assert sender == "worker"
                assert "Sahyadri Valley Resort" in await reader.read_all()
                await caller.disconnect()
                await asyncio.wait_for(tasks[0], 5)
            assert not call.history.items
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await source.aclose()
        await asyncio.gather(worker.disconnect(), caller.disconnect())
