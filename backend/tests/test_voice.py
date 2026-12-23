import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from livekit.agents import vad

from app.agent.providers import Providers
from app.agent.session import Call
from app.speech.pipeline import VoiceInput
from app.speech.providers import SpeechModels, build_speech
from .test_providers import Script
from .test_speech import config, silence, transcript

pytestmark = pytest.mark.asyncio


async def test_natural_pause_and_consecutive_turns(monkeypatch):
    # Keep the SDK's actual filters, thresholds, frame queues and padding.
    # Only replace ONNX probability outputs with known 32 ms windows.
    cfg = config(sarvam_api_key="", vad_silence_seconds=.8)
    models = build_speech(cfg)
    stream = models.detector.stream()
    scores = [1.] * 15 + [0.] * 10 + [1.] * 15 + [0.] * 36 + [1.] * 16 + [0.] * 36
    probabilities = iter(scores)
    monkeypatch.setattr(type(stream._model), "__call__", lambda *_: next(probabilities))
    monkeypatch.setattr(models.detector, "stream", lambda: stream)
    monkeypatch.setattr(models.fallback, "recognize", AsyncMock(return_value=transcript("हाँ")))
    events = []

    async def audio():
        for _ in scores:
            yield silence()

    try:
        async with Call(None) as call:
            await VoiceInput(call, models, cfg, lambda *args: events.append(args)).run(audio())
            assert events.count(("speech", "started")) == 2
            assert events.count(("speech", "ended")) == 2
            assert events.count(("final", "हाँ")) == 2
            assert models.fallback.recognize.await_count == 2
    finally:
        await models.aclose()


class Detector:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.closed = False

    def emit(self, kind):
        self.queue.put_nowait(Mock(type=kind, frames=[silence()]))

    def end_input(self):
        self.queue.put_nowait(None)

    def push_frame(self, frame):
        pass

    async def aclose(self):
        self.closed = True

    async def __aiter__(self):
        while event := await self.queue.get():
            yield event


async def test_voice_barge_in_preserves_history_and_stops_old_stream():
    detector = Detector()
    models = SpeechModels(Mock(stream=lambda: detector), None, AsyncMock())
    models.fallback.recognize.side_effect = [transcript("First"), transcript("दूसरा सवाल")]
    output = []
    ready = asyncio.Event()
    finished = asyncio.Event()

    def report(kind, value):
        if kind == "response":
            output.append(value)
            (ready if value == "partial" else finished).set()

    async def audio():
        for wait in [ready, finished]:
            detector.emit(vad.VADEventType.START_OF_SPEECH)
            detector.emit(vad.VADEventType.END_OF_SPEECH)
            detector.emit(vad.VADEventType.END_OF_SPEECH)  # duplicated endpoint
            await wait.wait()
        yield silence()

    model = Script("groq", ["partial", asyncio.Event()], ["second answer"])
    async with Call(Providers([model], 2)) as call:
        pipeline = VoiceInput(call, models, config(), report)
        await asyncio.wait_for(pipeline.run(audio()), 3)
        assert output == ["partial", "second answer"]
        assert len(model.requests) == 2
        assert model.requests[1].messages()[-2].interrupted
        assert model.requests[1].messages()[-1].text_content == "दूसरा सवाल"
        assert detector.closed
    assert model.closed and not call.history.items


@pytest.mark.parametrize("message", ["Byeee! Have a nice day.", "बाय बाय", "I'm all set now"])
async def test_greeting_during_farewell_cannot_restart_call(message):
    detector = Detector()
    models = SpeechModels(Mock(stream=lambda: detector), None, AsyncMock())
    models.fallback.recognize.side_effect = [transcript(message), transcript("Hi")]
    model = Script("groq", ["Bye", "ee, have a nice day!"])
    events = []
    closing = asyncio.Event()

    def report(kind, value):
        events.append(kind)
        if kind == "farewell":
            closing.set()

    async def audio():
        for _ in range(2):
            detector.emit(vad.VADEventType.START_OF_SPEECH)
            detector.emit(vad.VADEventType.END_OF_SPEECH)
            await closing.wait()
        yield silence()

    async with Call(Providers([model], 2)) as call:
        pipeline = VoiceInput(call, models, config(), report)
        await asyncio.wait_for(pipeline.run(audio()), 3)
        assert pipeline.closing
        assert events.count("farewell") == events.count("response_end") == 1
        assert models.fallback.recognize.await_count == 1
        assert len(model.requests) == int(message == "I'm all set now")


async def test_signoff_requires_terminal_farewell():
    from app.speech.closing import signed_off
    assert signed_off("Thank you for calling. Goodbye!")
    assert signed_off("धन्यवाद। आपका दिन शुभ हो।")
    assert not signed_off("You can say goodbye.")
    assert not signed_off("Bye, did you want to book a room?")
    assert not signed_off("Thank you!")
