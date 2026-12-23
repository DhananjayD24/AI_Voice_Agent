"""Optional real media transport test. Run with the rtc.yaml overlay."""
import asyncio
import json
import os
from .test_playback import Socket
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
    caller.on("data_received", lambda packet: destination.put_nowait(json.loads(packet.data)))
    audio = asyncio.Queue()
    caller.on("track_subscribed", lambda track, *_: audio.put_nowait(rtc.AudioStream(track)))
    replies = asyncio.Queue()

    stages = []

    def report(kind, text):
        stages.append(kind)
        replies.put_nowait((kind, text))

    class Tone(Socket):
        async def __anext__(self):
            event = await super().__anext__()
            event.frame = rtc.AudioFrame(b"\x00\x10" * 12000, 24000, 1, 12000)
            return event

    client = SimpleNamespace(stream=lambda **kw: Tone(), aclose=AsyncMock())
    monkeypatch.setattr("app.speech.playback.synthesizer", lambda *_: client)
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
                scores = iter([])
                monkeypatch.setattr(type(stream._model), "__call__", lambda *_: next(scores, 0.))
                monkeypatch.setattr(models.detector, "stream", lambda: stream)
                monkeypatch.setattr(models.fallback, "recognize",
                                    AsyncMock(return_value=transcript("Goodbye")))
                pipeline = VoiceInput(call, models, cfg, report)
                tasks.append(asyncio.create_task(run_input(pipeline, worker, "caller")))
                tasks.append(asyncio.create_task(send_replies(
                    SimpleNamespace(room=worker), "caller", replies)))
                while (event := await destination.get())["kind"] != "response":
                    assert event["kind"] != "error"
                assert "Sahyadri Valley Resort" in event["value"]
                async with aclosing(await audio.get()) as received:
                    async for chunk in received:
                        if any(chunk.frame.data):
                            break
                    else:
                        pytest.fail("Missing synthesized audio")
                while (await destination.get())["kind"] != "playback_end":
                    pass
                scores = iter([1.] * 16)
                for _ in range(160):
                    await source.capture_frame(silence(320))
                while (event := await destination.get())["kind"] != "response":
                    assert event["kind"] != "error"
                assert "Goodbye" in event["value"]
                await asyncio.wait_for(tasks[0], 5)
                assert stages.count("played") == 2
                assert "farewell" in stages
                await caller.disconnect()
            assert not call.history.items
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await source.aclose()
        await asyncio.gather(worker.disconnect(), caller.disconnect())
