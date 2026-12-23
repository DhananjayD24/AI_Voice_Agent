import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.speech.playback import Playback, spoken, synthesizer
from .test_speech import config, silence


class Socket:
    def __init__(self, error=False):
        self.error = error
        self.parts = []
        self.done = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def push_text(self, text):
        self.parts.append(text)

    def end_input(self):
        pass

    async def __anext__(self):
        if self.error:
            raise ConnectionError()
        if self.done:
            raise StopAsyncIteration
        self.done = True
        return SimpleNamespace(frame=silence())


def player():
    output = Mock(capture_frame=AsyncMock(), wait_for_playout=AsyncMock())
    result = Playback(config(), output, Mock())
    result.clients["en-IN"] = Mock(aclose=AsyncMock())
    return result


def test_pronunciation():
    assert spoken("21:00", "hi-IN") == "रात 9 बजे"
    assert spoken("21:30", "en-IN") == "9:30 PM"
    assert spoken("09:30 PM", "en-IN") == "09:30 PM"
    assert spoken("₹5,000/night", "en-IN") == "5000 rupees per night"
    assert spoken("5000 / night", "en-IN") == "5000 rupees per night"
    assert spoken("INR 5000 slash night", "hi-IN") == "5000 रुपये प्रति रात"
    assert spoken("12/05/2027", "en-IN") == "12/05/2027"
    text = spoken("Riya: ₹3,500.00 on 2027-02-10, ROOM-0A4 and +91 98765 43210", "en-IN")
    assert "3500 rupees" in text and "10 February 2027" in text
    assert "Room, 0 A 4" in text and "9 1 9 8 7 6 5 4 3 2 1 0" in text
    assert spoken("₹500", "hi-IN") == "500 रुपये"


@pytest.mark.asyncio
async def test_sarvam_plugin():
    for language in ("hi-IN", "en-IN"):
        engine = synthesizer(config(), language)
        assert engine.capabilities.streaming and engine.sample_rate == 24000
        await engine.aclose()


@pytest.mark.asyncio
async def test_audio_before_end_and_barge_in():
    p = player()
    socket = Socket()
    p.clients["en-IN"].stream.return_value = socket
    first = asyncio.Event()
    p.output.capture_frame.side_effect = lambda _: first.set()
    p.receive("response", "Welcome to ")
    p.receive("response", "our hotel! More text")
    await asyncio.wait_for(first.wait(), 1)
    assert socket.parts == ["Welcome to our hotel!"]
    p.receive("speech", "started")
    await asyncio.gather(p.task, return_exceptions=True)
    assert p.task.cancelled()
    p.output.clear_buffer.assert_called_once()
    await p.aclose()


@pytest.mark.asyncio
async def test_failure_is_bounded():
    p = player()
    p.clients["en-IN"].stream.side_effect = [Socket(True), Socket(True)]
    p.receive("response", "Hello")
    p.receive("response_end", "")
    await p.task
    assert p.clients["en-IN"].stream.call_count == 2
    assert any(c.args[0] == "audio_error" for c in p.report.call_args_list)
    await p.aclose()


@pytest.mark.asyncio
async def test_review_is_one_request_and_played_only_after_audio_finishes():
    p = player()
    socket = Socket()
    p.clients["en-IN"].stream.return_value = socket
    p.receive("response", "Meera, Luxury Villa, 10 June to 12 June, 3 guests, ₹18,000. Shall I book it?")
    p.receive("response_end", "")
    await p.task
    p.clients["en-IN"].stream.assert_called_once()
    assert "18000 rupees" in socket.parts[0]
    p.output.wait_for_playout.assert_awaited_once()
    assert [c.args[0] for c in p.report.call_args_list] == ["speaking", "played", "playback_end"]
    await p.aclose()


@pytest.mark.asyncio
async def test_overlap_preserves_order():
    p = player()
    release = asyncio.Event()
    second_started = asyncio.Event()

    class Ordered(Socket):
        async def __anext__(self):
            event = await super().__anext__()
            if self.parts[0].startswith("First"):
                await release.wait()
            else:
                second_started.set()
            event.frame = self.parts[0]
            return event

    p.clients["en-IN"].stream.side_effect = lambda **kw: Ordered()
    p.receive("response", "First phrase.")
    p.receive("response", "Second phrase.")
    await asyncio.wait_for(second_started.wait(), 1)
    p.output.capture_frame.assert_not_awaited()
    release.set()
    p.receive("response_end", "")
    await asyncio.wait_for(p.task, 1)
    assert [c.args[0] for c in p.output.capture_frame.await_args_list] == [
        "First phrase.", "Second phrase."]
    await p.aclose()


@pytest.mark.asyncio
async def test_partial_price_and_hindi_preserved():
    p = player()
    q = asyncio.Queue()
    for token in ["The nightly rate is ", "₹5,", "000 / ni", "ght including taxes.", None]:
        q.put_nowait(token)
    assert [spoken(part, "en-IN") async for part in p._phrases(q)] == [
        "The nightly rate is", "5000 rupees per night including taxes."]
    q.put_nowait("हमारे होटल में आपको ")
    chunks = p._phrases(q)
    assert (await asyncio.wait_for(anext(chunks), 1)).strip() == "हमारे होटल में आपको"
    await chunks.aclose()
    await p.aclose()


@pytest.mark.asyncio
async def test_livekit_audio_releases_blocked_llm_before_sentence_end():
    """Neither provider can finish unless the first real SDK frame reaches output."""
    import base64
    from aiohttp import ClientSession, web
    from aiohttp.test_utils import TestServer
    from livekit.plugins import sarvam
    from app.agent.providers import Providers
    from app.agent.session import Call
    from .test_providers import Script

    audio = asyncio.Event()
    received = []

    async def handle(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for message in ws:
            data = message.json()
            if data["type"] == "text":
                received.append(data["data"]["text"])
            elif data["type"] == "flush":
                pcm = base64.b64encode(bytes((1, 16)) * 4800).decode()
                await ws.send_json({"type": "audio", "data": {"audio": pcm}})
                await ws.send_json({"type": "event", "data": {"event_type": "final"}})
        return ws

    app = web.Application()
    app.router.add_get("/ws", handle)
    model = Script("groq", ["Our ", "restaurant ", "serves ", "breakfast ", audio, "until ten."])
    async with TestServer(app) as server, ClientSession() as http, Call(Providers([model], 4)) as call:
        p = player()
        p.clients["en-IN"] = sarvam.TTS(
            api_key="test", model="bulbul:v3", speaker="simran", target_language_code="en-IN",
            http_session=http, ws_url=str(server.make_url("/ws").with_scheme("ws")),
            speech_sample_rate=24000, output_audio_codec="linear16", min_buffer_size=30)
        p.output.capture_frame.side_effect = lambda frame: audio.set()
        try:
            async with asyncio.timeout(5):
                async for part in call.stream("Breakfast hours?"):
                    if part == "until ten.":
                        assert audio.is_set()
                    p.receive("response", part)
                assert audio.is_set()
                p.receive("response_end", "")
                await p.task
            assert " ".join(" ".join(received).split()) == "Our restaurant serves breakfast until ten."
            p.output.wait_for_playout.assert_awaited_once()
        finally:
            await p.aclose()


@pytest.mark.asyncio
async def test_barge_in_cancels_both_streams_before_any_frame():
    p = player()
    active = set()
    started = asyncio.Event()

    class Blocked(Socket):
        async def __anext__(self):
            active.add(self)
            if len(active) == 2:
                started.set()
            try:
                await asyncio.Event().wait()
            finally:
                active.remove(self)

    p.clients["en-IN"].stream.side_effect = lambda **kw: Blocked()
    for part in ("First sentence.", "Next sentence.", "Queued sentence."):
        p.receive("response", part)
    await asyncio.wait_for(started.wait(), 1)
    p.receive("speech", "started")
    await asyncio.gather(p.task, return_exceptions=True)
    assert not active and p.clients["en-IN"].stream.call_count == 2
    p.output.capture_frame.assert_not_awaited()
    p.output.clear_buffer.assert_called_once()
    await p.aclose()


@pytest.mark.asyncio
async def test_pause_releases_complete_words_without_splitting_last_token():
    p = player()
    q = asyncio.Queue()
    q.put_nowait("We offer break")
    pieces = p._phrases(q)
    assert (await asyncio.wait_for(anext(pieces), 1)).strip() == "We offer"
    q.put_nowait("fast.")
    q.put_nowait(None)
    assert [part async for part in pieces] == ["breakfast."]
    await p.aclose()
