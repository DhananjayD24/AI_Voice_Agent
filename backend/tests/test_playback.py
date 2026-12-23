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
