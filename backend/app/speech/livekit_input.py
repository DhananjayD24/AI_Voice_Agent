"""LiveKit console and WebRTC input share the same interruptible speech pipeline."""
import asyncio
from collections.abc import AsyncIterable

from livekit import rtc
from livekit.agents import Agent, AgentSession, ErrorEvent, ModelSettings, room_io, stt

from .playback import Playback
from .pipeline import VoiceInput


class Receptionist(Agent):
    def __init__(self, pipeline: VoiceInput):
        super().__init__(instructions="Route microphone input to the existing Arya call.")
        self.pipeline = pipeline

    async def stt_node(self, audio: AsyncIterable[rtc.AudioFrame],
                       model_settings: ModelSettings) -> None:
        # This pipeline owns endpointing and invokes Call.stream exactly once.
        # Do not feed the same utterance to a second AgentSession reply loop.
        await self.pipeline.run(audio)


def input_session(pipeline: VoiceInput) -> AgentSession:
    models = pipeline.models
    session = AgentSession(
        stt=models.primary or models.fallback, vad=None, llm=None, tts=None,
        turn_handling={"turn_detection": "manual", "preemptive_generation": {"enabled": False}},
    )

    @session.on("error")
    def handled(event: ErrorEvent) -> None:
        # The per-turn decoder already owns fallback. A failed socket must
        # not bring down the whole room after several primary outages.
        if isinstance(event.error, stt.STTError):
            event.error.recoverable = True

    return session


def room_options(identity: str | None = None) -> room_io.RoomOptions:
    options = room_io.RoomOptions(
        audio_input=room_io.AudioInputOptions(sample_rate=16000, num_channels=1, frame_size_ms=20),
        audio_output=room_io.AudioOutputOptions(sample_rate=24000), text_input=False, text_output=False, video_input=False,
        close_on_disconnect=True,
    )
    if identity:
        options.participant_identity = identity
    return options


async def property_name(call) -> str | None:
    # Read the local snapshot while RTC connects. Bound filesystem delays.
    try:
        async with asyncio.timeout(1.5):
            info = await call.state.invoke(call.registry, "get_hotel_info", '{"topic":"name"}')
            return info["data"].get("name")
    except TimeoutError:
        return None


async def run_input(pipeline: VoiceInput, room: rtc.Room, identity: str | None) -> None:
    """Close the input when the participant disconnects or Arya's call expires."""
    async with input_session(pipeline) as session:
        disconnected = asyncio.Event()
        session.on("close", lambda _: disconnected.set())
        pipeline.call.voice = True
        async with asyncio.TaskGroup() as startup:
            name = startup.create_task(property_name(pipeline.call))
            await session.start(agent=Receptionist(pipeline), room=room,
                                room_options=room_options(identity), record=False)
        report = pipeline.report
        close_timer = None

        def playback_event(kind: str, value: str) -> None:
            report(kind, value)
            if kind == "played" and pipeline.call.review:
                pipeline.call.played_review = pipeline.call.review.request_id
            if kind == "playback_end" and pipeline.closing:
                disconnected.set()

        player = Playback(pipeline.config, session.output.audio, playback_event)

        def route(kind: str, value: str) -> None:
            nonlocal close_timer
            if kind == "farewell":
                report("farewell", "")
                # Bound teardown even if the TTS stream or output device stalls.
                close_timer = asyncio.get_running_loop().call_later(12, disconnected.set)
                if player.queue is not None and player.task and player.task.done():
                    disconnected.set()
                return
            player.receive(kind, value)
            report(kind, value)

        pipeline.report = route
        report("ready", "")
        if not pipeline._generation and (greeting := pipeline.call.open_voice(name.result())):
            route("response", greeting)
            route("response_end", "")
        waits = [asyncio.create_task(event.wait())
                 for event in (pipeline.call.closed, disconnected)]
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if close_timer:
                close_timer.cancel()
            pipeline.report = report
            await player.aclose()
            for task in waits:
                task.cancel()
            await asyncio.gather(*waits, return_exceptions=True)
