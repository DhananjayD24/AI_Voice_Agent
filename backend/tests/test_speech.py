from contextlib import aclosing

import pytest
from livekit import rtc
from livekit.agents import vad
from livekit.plugins import groq, sarvam, silero
from pydantic import ValidationError

from app.core.config import Settings
from app.speech.providers import build_speech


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
