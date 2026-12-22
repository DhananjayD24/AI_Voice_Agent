"""Offline transport checks using the actual LiveKit AgentSession."""
import asyncio
from contextlib import aclosing
from unittest.mock import AsyncMock, Mock

import pytest
from livekit.agents import llm
from livekit.agents.voice import io

from agent import send_replies
from app.agent.providers import Providers
from app.agent.session import Call
from app.speech.livekit_input import Receptionist, input_session, room_options
from app.speech.pipeline import VoiceInput
from app.speech.providers import build_speech
from .test_providers import Script
from .test_speech import config, silence, transcript

pytestmark = pytest.mark.asyncio


class Microphone(io.AudioInput):
    def __init__(self):
        super().__init__(label="synthetic")
        self.frames = asyncio.Queue()

    async def __anext__(self):
        return await self.frames.get()


async def test_real_session_audio_to_greeting_and_tool(monkeypatch):
    cfg = config(sarvam_api_key="")
    models = build_speech(cfg)
    stream = models.detector.stream()
    scores = iter([1.] * 16 + [0.] * 40)
    monkeypatch.setattr(type(stream._model), "__call__", lambda *_: next(scores))
    monkeypatch.setattr(models.detector, "stream", lambda: stream)
    monkeypatch.setattr(models.fallback, "recognize", AsyncMock(
        return_value=transcript("Hello, pool timings क्या हैं?")))
    model = Script("groq", [llm.FunctionToolCall(name="get_hotel_info",
                   arguments='{"topic":"pool"}', call_id="lookup")], ["07:00 to 19:00"])
    mic = Microphone()
    done = asyncio.Event()
    output = []

    def report(key, text):
        if key == "response_end":
            done.set()
        if key == "response":
            output.append(text)

    async with aclosing(models), Call(Providers([model], 2)) as call:
        pipeline = VoiceInput(call, models, cfg, report)
        async with input_session(pipeline) as session:
            session.input.audio = mic
            await session.start(agent=Receptionist(pipeline), record=False)
            for _ in range(56):
                mic.frames.put_nowait(silence())
            await asyncio.wait_for(done.wait(), 5)
            assert "Sahyadri Valley Resort" in "".join(output)
            assert output[-1] == "07:00 to 19:00"
            assert len(call.state.results) == 2
            assert "07:00" in model.requests[-1].items[-1].output
            assert models.fallback.recognize.await_count == 1
    assert model.closed and not call.history.items


async def test_room_text_targets_only_caller():
    options = room_options("caller")
    assert not options.audio_output and not options.text_input
    assert options.audio_input.sample_rate == 16000 and options.participant_identity == "caller"
    ctx = Mock()
    writer = AsyncMock()
    done = asyncio.Event()
    writer.aclose.side_effect = done.set
    ctx.room.local_participant.stream_text = AsyncMock(return_value=writer)
    replies = asyncio.Queue()
    for part in ["Hello", " there", None]:
        replies.put_nowait(part)
    task = asyncio.create_task(send_replies(ctx, "caller", replies))
    try:
        await asyncio.wait_for(done.wait(), 2)
        ctx.room.local_participant.stream_text.assert_awaited_once_with(
            topic="arya.response", destination_identities=["caller"])
        assert [c.args[0] for c in writer.write.await_args_list] == ["Hello", " there"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
