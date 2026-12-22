import asyncio
from unittest.mock import AsyncMock, Mock
from contextlib import aclosing

import pytest
from livekit import rtc
from livekit.agents import APIStatusError, stt, vad
from livekit.plugins import groq, sarvam, silero
from pydantic import ValidationError

from app.core.config import Settings
from app.speech.providers import SpeechModels, build_speech
from app.speech.recognition import Utterance


def config(**overrides):
    params = dict(sarvam_api_key="test", groq_api_key="test", stt_keyterms="Deluxe, Lonavala")
    return Settings(_env_file=None, **(params | overrides))


def silence(samples=512):
    return rtc.AudioFrame.create(16000, 1, samples)


@pytest.mark.asyncio
async def test_official_plugins_and_real_silero_silence():
    models = build_speech(config())
    try:
        assert isinstance(models.detector, silero.VAD)
        assert isinstance(models.primary, sarvam.STT) and models.primary.capabilities.streaming
        assert isinstance(models.fallback, groq.STT) and not models.fallback.capabilities.streaming
        async with aclosing(models.detector.stream()) as stream:
            for _ in range(40):
                stream.push_frame(silence())
            stream.end_input()
            events = [event.type async for event in stream]
            assert events and set(events) == {vad.VADEventType.INFERENCE_DONE}
    finally:
        await models.aclose()


def test_configuration_guards():
    with pytest.raises(ValidationError):
        config(vad_silence_seconds=-1)
    with pytest.raises(ValueError, match="SARVAM_API_KEY"):
        build_speech(config(sarvam_api_key="", groq_api_key=""))


def transcript(text, kind=stt.SpeechEventType.FINAL_TRANSCRIPT):
    return stt.SpeechEvent(type=kind, alternatives=[stt.SpeechData(language="hi-IN", text=text)])


class Stream:
    def __init__(self):
        self.events = asyncio.Queue()
        self.frames = []
        self.closed = self.ended = False

    def push_frame(self, frame):
        self.frames.append(frame)

    def end_input(self):
        self.ended = True

    async def aclose(self):
        self.closed = True

    async def __aiter__(self):
        while (item := await self.events.get()) is not None:
            if isinstance(item, Exception):
                raise item
            yield item


def setup_stream():
    stream = Stream()
    primary = Mock()
    primary.stream.return_value = stream
    fallback = AsyncMock()
    fallback.recognize.return_value = transcript("पूरा वाक्य")
    models = SpeechModels(Mock(), primary, fallback)
    events = []
    turn = Utterance(models, config(stt_timeout_seconds=.05), lambda *args: events.append(args))
    return turn, stream, fallback, events


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["My name is Riya, 9876543210", "कल तीन मेहमान आएंगे",
                                  "28 December को Deluxe Room for 2 guests"])
async def test_streams_before_endpoint_and_commits_once(text):
    turn, stream, backup, output = setup_stream()
    turn.push([silence()])
    stream.events.put_nowait(transcript("preview", stt.SpeechEventType.INTERIM_TRANSCRIPT))
    await asyncio.sleep(0)
    assert stream.frames and not stream.ended and ("partial", "preview") in output
    for part in [text, text, "please"]:
        stream.events.put_nowait(transcript(part))
    stream.events.put_nowait(None)
    assert await turn.finish([silence()]) == text + " please"
    assert await turn.finish([silence()]) is None
    assert stream.closed and sum(k == "final" for k, _ in output) == 1
    backup.recognize.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["429", "timeout", "empty", "disconnect"])
async def test_whisper_gets_whole_segment(reason):
    turn, stream, backup, output = setup_stream()
    if reason == "429":
        stream.events.put_nowait(APIStatusError("quota", status_code=429))
    if reason == "empty":
        stream.events.put_nowait(None)
    if reason == "disconnect":
        stream.events.put_nowait(transcript("incomplete"))
        stream.events.put_nowait(ConnectionError())
    segment = [silence(), silence()]
    turn.push(segment[:1])
    assert await turn.finish(segment) == "पूरा वाक्य"
    backup.recognize.assert_awaited_once()
    assert backup.recognize.await_args.args[0] is segment
    assert stream.closed and ("provider", "Groq Whisper") in output


@pytest.mark.asyncio
async def test_outage_never_uses_partial(caplog):
    turn, stream, backup, output = setup_stream()
    stream.events.put_nowait(transcript("private", stt.SpeechEventType.INTERIM_TRANSCRIPT))
    stream.events.put_nowait(ConnectionError("private"))
    backup.recognize.side_effect = ConnectionError("private")
    assert await turn.finish([silence()]) is None
    assert not any(key == "final" for key, _ in output)
    assert "private" not in caplog.text


@pytest.mark.asyncio
async def test_real_sarvam_stream_over_loopback(monkeypatch):
    """Exercise the pinned plugin's audio transport, flush and final decoding offline."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    received = asyncio.Event()

    async def socket(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for message in ws:
            body = message.json()
            if "audio" in body:
                assert body["audio"]["sample_rate"] == 16000
                received.set()
            if body.get("type") == "flush":
                await ws.send_json({"type": "data", "data": {
                    "request_id": "one", "language_code": "hi-IN",
                    "transcript": "मुझे Deluxe Room चाहिए", "speech_end": .4,
                }})
        return ws

    app = web.Application()
    app.router.add_get("/ws", socket)
    async with TestServer(app) as server:
        monkeypatch.setattr("livekit.plugins.sarvam.stt.SARVAM_STT_STREAMING_URL",
                            str(server.make_url("/ws").with_scheme("ws")))
        cfg = config(groq_api_key="", stt_timeout_seconds=3)
        models = build_speech(cfg)
        turn = Utterance(models, cfg, lambda *_: None)
        try:
            turn.push([silence(8000)])
            await asyncio.wait_for(received.wait(), 3)
            assert await turn.finish([]) == "मुझे Deluxe Room चाहिए"
        finally:
            await turn.aclose()
            await models.aclose()


@pytest.mark.asyncio
async def test_real_whisper_request_preserves_audio_and_auto_language():
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    received = []

    async def transcribe(request):
        form = await request.post()
        received.append((form["model"], form["file"].file.read(), form.get("language")))
        return web.json_response({"text": "Ravi 9876543210, 2 rooms कल"})

    app = web.Application()
    app.router.add_post("/v1/audio/transcriptions", transcribe)
    async with TestServer(app) as server:
        backup = groq.STT(api_key="test", base_url=str(server.make_url("/v1")),
                          detect_language=True, model="whisper-large-v3-turbo")
        models = SpeechModels(Mock(), None, backup)
        turn = Utterance(models, config(), lambda *_: None)
        try:
            frames = [silence(2400), silence(3200)]
            assert await turn.finish(frames) == "Ravi 9876543210, 2 rooms कल"
            model, wav, language = received[0]
            assert model == "whisper-large-v3-turbo"
            assert wav == rtc.combine_audio_frames(frames).to_wav_bytes()
            assert language is None
        finally:
            await models.aclose()


@pytest.mark.asyncio
async def test_cancel_during_flush_does_not_replay_audio():
    turn, stream, backup, _ = setup_stream()
    task = asyncio.create_task(turn.finish([silence()]))
    await asyncio.sleep(0)
    assert stream.ended
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stream.closed
    backup.recognize.assert_not_called()
