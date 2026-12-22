"""One Sarvam stream per Silero utterance, with a complete Whisper replay on failure."""
import asyncio
import logging
from collections.abc import Callable
from time import perf_counter

from livekit import rtc
from livekit.agents import APIConnectOptions, stt

from app.core.config import Settings
from .providers import SpeechModels

Report = Callable[[str, str], None]
log = logging.getLogger("arya.stt")
Event = stt.SpeechEventType


class Utterance:
    """Own a single live stream. Only finish() can commit a transcript."""

    def __init__(self, models: SpeechModels, config: Settings, report: Report):
        self.models = models
        self.config = config
        self.report = report
        self.stream: stt.RecognizeStream | None = None
        self.reader: asyncio.Task[str] | None = None
        self.finished = False
        self.failed = False
        if models.primary:
            try:
                self.stream = models.primary.stream(conn_options=APIConnectOptions(
                    timeout=config.stt_timeout_seconds, max_retry=0))
                self.reader = asyncio.create_task(self._read(self.stream))
                report("provider", "Sarvam streaming")
            except Exception:
                log.warning("sarvam_open_failed")
        if not self.reader:
            report("provider", "Groq Whisper (buffering)" if models.fallback else "unavailable")

    def push(self, frames: list[rtc.AudioFrame]) -> None:
        """Forward live audio without blocking VAD on network I/O."""
        if self.stream and self.reader and not self.reader.done() and not self.finished and not self.failed:
            try:
                for frame in frames:
                    self.stream.push_frame(frame)
            except RuntimeError:
                # A disconnected SDK stream can reject pushes before its reader exits.
                self.failed = True

    async def _read(self, stream: stt.RecognizeStream) -> str:
        segments: list[str] = []
        seen = set()
        async for event in stream:
            if not event.alternatives:
                continue
            data = event.alternatives[0]
            text = data.text.strip()
            if not text:
                continue
            if event.type == Event.INTERIM_TRANSCRIPT:
                self.report("partial", text)
            elif event.type == Event.FINAL_TRANSCRIPT:
                key = (data.start_time, data.end_time, text)
                if key in seen:
                    continue
                seen.add(key)
                segments.append(text)
                # Sarvam may finalize shorter segments during a natural pause.
                # They are previews until the local VAD endpoint.
                if not self.finished:
                    self.report("partial", " ".join(segments))
        return " ".join(segments)

    async def aclose(self) -> None:
        if self.reader:
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
            self.reader = None
        if self.stream:
            await self.stream.aclose()
            self.stream = None

    async def finish(self, frames: list[rtc.AudioFrame]) -> str | None:
        """Wait for the primary's flush, or decode Silero's entire buffered segment."""
        if self.finished:
            return None
        self.finished = True
        started = perf_counter()
        text = ""
        provider = "Sarvam"
        try:
            if self.stream and self.reader and not self.failed:
                async with asyncio.timeout(self.config.stt_timeout_seconds):
                    self.stream.end_input()
                    text = await self.reader
        except Exception as exc:
            log.warning("sarvam_failed reason=%s", type(exc).__name__)
        finally:
            await self.aclose()
        if not text and self.models.fallback and frames:
            provider = "Groq Whisper"
            self.report("provider", provider)
            try:
                timeout = self.config.stt_fallback_seconds
                async with asyncio.timeout(timeout):
                    event = await self.models.fallback.recognize(
                        frames, conn_options=APIConnectOptions(max_retry=0, timeout=timeout))
                if event.type == Event.FINAL_TRANSCRIPT and event.alternatives:
                    text = event.alternatives[0].text.strip()
            except Exception as exc:
                log.warning("whisper_failed reason=%s", type(exc).__name__)
        elapsed = (perf_counter() - started) * 1000
        self.report("stt", f"{provider} endpoint to result: {elapsed:.0f} ms")
        if not text:
            self.report("error", "No final transcript. Please repeat.")
            return None
        self.report("final", text)
        return text
