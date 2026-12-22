"""One set of official LiveKit models per call. No shared recognition state."""
import asyncio
from dataclasses import dataclass

from livekit.agents import stt, vad
from livekit.plugins import groq, sarvam, silero

from app.core.config import Settings


@dataclass
class SpeechModels:
    detector: vad.VAD
    primary: stt.STT | None
    fallback: stt.STT | None

    async def aclose(self) -> None:
        await asyncio.gather(*(model.aclose() for model in (self.primary, self.fallback)
                               if model is not None), return_exceptions=True)


def build_speech(config: Settings) -> SpeechModels:
    """Auto-detect language, keeping code-mixed speech in the source language."""
    sarvam_key = config.sarvam_api_key.get_secret_value().strip()
    groq_key = config.groq_api_key.get_secret_value().strip()
    if not sarvam_key and not groq_key:
        raise ValueError("Configure SARVAM_API_KEY or GROQ_API_KEY for speech input.")
    terms = [term.strip() for term in config.stt_keyterms.split(",") if term.strip()]
    detector = silero.VAD.load(
        min_speech_duration=config.vad_min_speech_seconds,
        min_silence_duration=config.vad_silence_seconds,
        prefix_padding_duration=max(.4, config.vad_min_speech_seconds + .2),
        max_buffered_speech=120,
    )
    primary = sarvam.STT(
        api_key=sarvam_key, model=config.sarvam_stt_model,
        language=config.sarvam_stt_language, mode=config.sarvam_stt_mode,
        sample_rate=16000, flush_signal=True,
        keyterms=(terms or None) if config.sarvam_stt_model == "saaras:v4" else None,
    ) if sarvam_key else None
    whisper = groq.STT(
        api_key=groq_key, model="whisper-large-v3-turbo", detect_language=True,
        prompt=", ".join(terms) if terms else "",
    ) if groq_key else None
    return SpeechModels(detector, primary, whisper)
