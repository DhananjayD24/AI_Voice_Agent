"""Incremental speech synthesis. Only the playback copy of text is normalized."""
import asyncio
import logging
import re
from datetime import date
from time import perf_counter

from livekit.agents import APIConnectOptions, tts
from livekit.agents.voice import io
from livekit.plugins import sarvam

from app.core.config import Settings
from .recognition import Report

log = logging.getLogger("arya.speech")
BREAK = re.compile(r"(?<!\d)[.!?।](?=\s|$)|(?<=\d)[.!?।](?=\s)|[;:\n](?=\s)")
HINDI = re.compile(r"[\u0900-\u097f]|\b(aap|aapka|hai|hain|chahiye|ji|kya|namaste|liye)\b", re.I)


def spoken(text: str, language: str) -> str:
    """Keep proper names intact and separate numbers that must be spoken digit by digit."""
    def day(match: re.Match) -> str:
        try:
            value = date.fromisoformat(match[0])
        except ValueError:
            return match[0]
        return f"{value.day} {value:%B %Y}"

    def price(match: re.Match) -> str:
        amount = match[1].replace(",", "")
        return amount.removesuffix(".00") + (" रुपये" if language == "hi-IN" else " rupees")

    rate = "प्रति रात" if language == "hi-IN" else "per night"
    text = re.sub(r"(?i)(?:₹|INR|Rs\.?)?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/|slash)\s*(?:night|रात)(?=\s|[.,!?।]|$)",
                  lambda m: " " + price(m) + " " + rate, text)
    text = re.sub(r"(?i)(?:/|slash\s+)\s*(?:night|रात)(?=\s|[.,!?।]|$)", " " + rate, text)
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", day, text)
    text = re.sub(r"(?:₹|INR\s*|Rs\.?\s*)\s*(\d[\d,]*\d(?:\.\d{1,2})?|\d)", price, text)
    text = re.sub(r"\b(ROOM|TABLE)-([A-Z0-9]+)\b",
                  lambda m: m[1].title() + ", " + " ".join(m[2]), text)
    text = re.sub(r"(?<!\d)(?:\+91[ -]?)?[6-9](?:[ -]?\d){9}(?!\d)",
                  lambda m: " ".join(re.findall(r"\d", m[0])), text)
    return " ".join(re.sub(r"[*_#\x60]", "", text).split())


def synthesizer(config: Settings, language: str) -> tts.TTS:
    key = config.sarvam_api_key.get_secret_value().strip()
    if not key:
        raise ValueError("Missing speech credentials")
    return sarvam.TTS(
        api_key=key, model=config.sarvam_tts_model, speaker=config.sarvam_tts_voice,
        target_language_code=language, pace=config.sarvam_tts_pace,
        dict_id=config.sarvam_tts_dictionary_id or None,
        speech_sample_rate=24000, min_buffer_size=30, output_audio_codec="linear16",
    )


class Playback:
    """One active response per call, with cancellable input and LiveKit playout."""

    def __init__(self, config: Settings, output: io.AudioOutput, report: Report):
        self.config = config
        self.output = output
        self.report = report
        self.clients: dict[str, tts.TTS] = {}
        self.queue: asyncio.Queue[str | None] | None = None
        self.task: asyncio.Task | None = None
        self.endpoint = 0.0
        self.first_text = 0.0
        self.sent = False

    def receive(self, kind: str, value: str) -> None:
        if kind == "speech" and value == "started":
            self.interrupt()
        elif kind == "speech" and value == "ended":
            self.endpoint = perf_counter()
        elif kind == "response":
            if self.queue is None:
                self.sent = False
                self.first_text = perf_counter()
                self.queue = asyncio.Queue()
                self.task = asyncio.create_task(self._play(self.queue))
            # Keep the long reference visible without reading sixteen characters.
            if value.startswith(("Booking confirmed. Reference: ", "बुकिंग हो गई। Reference: ")):
                value = value.split(" Reference: ")[0]
            self.queue.put_nowait(value)
        elif kind == "response_end" and self.queue is not None:
            self.queue.put_nowait(None)

    def interrupt(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            self.output.clear_buffer()
        self.queue = None

    async def aclose(self) -> None:
        self.interrupt()
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)
        await asyncio.gather(*(client.aclose() for client in self.clients.values()),
                             return_exceptions=True)

    async def _phrases(self, queue: asyncio.Queue):
        buffer = ""
        while (part := await queue.get()) is not None:
            # A complete short scripted response can use a single WebSocket turn.
            if not buffer and 20 <= len(part) <= 220 and part.rstrip().endswith(("?", "!", ".", "।")):
                yield part
                continue
            buffer += part
            while True:
                match = BREAK.search(buffer)
                boundary = match.end() if match else 0
                if not boundary and len(buffer) >= 90:
                    boundary = buffer.rfind(" ", 40, 90)
                if boundary <= 0:
                    break
                yield buffer[:boundary]
                buffer = buffer[boundary:]
        if buffer.strip():
            yield buffer

    async def _play(self, queue: asyncio.Queue) -> None:
        try:
            async for phrase in self._phrases(queue):
                language = self.config.sarvam_tts_language
                if language == "auto":
                    language = "hi-IN" if HINDI.search(phrase) else "en-IN"
                text = spoken(phrase, language)
                if not text:
                    continue
                if language not in self.clients:
                    self.clients[language] = synthesizer(self.config, language)
                await self._synthesize(self.clients[language], text, queue)
            if self.sent:
                self.output.flush()
                await self.output.wait_for_playout()
                if queue is self.queue:
                    self.report("played", "")
        except Exception as exc:
            log.warning("synthesis_failed reason=%s", type(exc).__name__)
            if queue is self.queue:
                self.output.clear_buffer()
                self.report("audio_error", "Audio unavailable. Follow the transcript.")
        finally:
            if queue is self.queue:
                self.report("playback_end", "")

    async def _synthesize(self, client: tts.TTS, text: str, queue: asyncio.Queue) -> None:
        timeout = self.config.tts_timeout_seconds
        options = APIConnectOptions(max_retry=0, timeout=timeout)
        started = perf_counter()
        delivered = False
        for attempt in range(2):
            try:
                async with client.stream(conn_options=options) as stream:
                    stream.push_text(text)
                    stream.end_input()
                    while True:
                        async with asyncio.timeout(timeout):
                            event = await anext(stream, None)
                        if event is None:
                            break
                        if queue is not self.queue:
                            return
                        if not self.sent:
                            now = perf_counter()
                            self.report("speaking", "")
                            log.info("tts_first_audio_ms=%.1f endpoint_to_audio_ms=%.1f",
                                     (now - started) * 1000,
                                     (now - (self.endpoint or self.first_text)) * 1000)
                            self.sent = True
                        delivered = True
                        await self.output.capture_frame(event.frame)
                if delivered:
                    return
                raise RuntimeError("No synthesized audio")
            except Exception as exc:
                if attempt or delivered or not getattr(exc, "retryable", True):
                    raise
                await asyncio.sleep(.15)
