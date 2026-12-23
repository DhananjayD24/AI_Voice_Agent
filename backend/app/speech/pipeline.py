"""Silero endpointing and overlapping streaming recognition, independent of transport."""
import asyncio
from collections.abc import AsyncIterable
from contextlib import aclosing
from time import perf_counter

from livekit import rtc
from livekit.agents import vad

from app.agent.review import decision
from app.agent.session import Call
from app.core.config import Settings
from .closing import farewell, signed_off
from .providers import SpeechModels
from .recognition import Report, Utterance


class VoiceInput:
    def __init__(self, call: Call, models: SpeechModels, config: Settings, report: Report):
        self.call = call
        self.models = models
        self.config = config
        self.report = report
        self.closing = False
        self._generation = 0
        self._consent = None
        self._results: asyncio.Queue[tuple[int, asyncio.Task] | None] = asyncio.Queue()

    async def _respond(self) -> None:
        # Results stay in speech order even when one utterance needs Whisper.
        # If more speech starts before the last final arrives, combine both.
        pending = []
        last_generation = -1
        while (item := await self._results.get()) is not None:
            generation, task = item
            text = await task
            # A final belongs to exactly one VAD endpoint. A later deliberate
            # repetition (including a fresh confirmation) has its own generation.
            if generation <= last_generation:
                continue
            last_generation = generation
            if text:
                pending.append(text)
            if generation != self._generation or not pending:
                continue
            if self.call.closed.is_set():
                return
            message = " ".join(pending)
            pending.clear()
            if goodbye := farewell(message):
                self.closing = True
                self.report("farewell", "")
                self.report("response", goodbye)
                self.report("response_end", "")
                return
            started = perf_counter()
            first = True
            consent, self._consent = self._consent, None
            if decision(message) != "approve":
                consent = None
            ending = ""
            async with aclosing(self.call.stream(message, confirmation_id=consent)) as parts:
                async for part in parts:
                    if generation != self._generation:
                        break
                    if first:
                        self.report("latency", f"final to first text: {(perf_counter()-started)*1000:.0f} ms")
                        first = False
                    ending = (ending + part)[-512:]
                    self.report("response", part)
            if generation == self._generation and not self.call.review and signed_off(ending):
                self.closing = True
                self.report("farewell", "")
            self.report("response_end", "")
            if self.closing:
                return

    async def run(self, audio: AsyncIterable[rtc.AudioFrame]) -> None:
        """Feed Silero continuously. Its onset includes pre-roll and its end has the full clip."""
        async with aclosing(self.models.detector.stream()) as detector:
            async def feed() -> None:
                async for frame in audio:
                    detector.push_frame(frame)
                detector.end_input()

            active = None
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(feed())
                tasks.create_task(self._respond())
                try:
                    async for event in detector:
                        if self.closing:
                            continue
                        if event.type == vad.VADEventType.START_OF_SPEECH and active is None:
                            self._generation += 1
                            self._consent = self.call.played_review
                            self.call.played_review = None
                            self.report("speech", "started")
                            self.call.touch()
                            active = Utterance(self.models, self.config, self.report)
                            active.push(event.frames)
                            await self.call.interrupt()
                        elif event.type == vad.VADEventType.INFERENCE_DONE and active:
                            active.push(event.frames)
                            self.call.touch()
                        elif event.type == vad.VADEventType.END_OF_SPEECH and active:
                            self.report("speech", "ended")
                            self.call.touch()
                            result = tasks.create_task(active.finish(event.frames))
                            self._results.put_nowait((self._generation, result))
                            active = None
                finally:
                    if active:
                        await active.aclose()
                    self._results.put_nowait(None)
