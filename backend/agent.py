"""LiveKit discovers 'server' for both local console and room worker commands."""
import asyncio
import logging
from contextlib import aclosing

from livekit.agents import AgentServer, AutoSubscribe, JobContext, cli

from app.agent.session import Call
from app.core.config import settings
from app.speech.livekit_input import run_input
from app.speech.pipeline import VoiceInput
from app.speech.providers import build_speech

server = AgentServer(
    ws_url=settings.livekit_url or None,
    api_key=settings.livekit_api_key.get_secret_value() or None,
    api_secret=settings.livekit_api_secret.get_secret_value() or None,
)


def console_report(kind: str, value: str) -> None:
    """Display transcripts locally only. Keep raw speech out of application logs."""
    if kind == "response":
        print(value, end="", flush=True)
    elif kind == "response_end":
        print(flush=True)
    elif kind == "latency":
        print(f"[{value}]\nArya> ", end="", flush=True)
    else:
        print(f"[{kind}] {value}", flush=True)


async def send_replies(ctx: JobContext, identity: str, queue: asyncio.Queue) -> None:
    """Stream text only to the caller associated with this job."""
    while True:
        part = await queue.get()
        if part is None:
            continue
        writer = await ctx.room.local_participant.stream_text(
            topic="arya.response", destination_identities=[identity])
        try:
            while part is not None:
                await writer.write(part)
                part = await queue.get()
        finally:
            await writer.aclose()


@server.rtc_session(agent_name=settings.livekit_agent_name)
async def entrypoint(ctx: JobContext) -> None:
    identity = None
    replies = asyncio.Queue()

    def report(kind: str, value: str) -> None:
        if ctx.is_fake_job:
            console_report(kind, value)
        elif kind in ("response", "response_end"):
            replies.put_nowait(value if kind == "response" else None)
        elif kind == "error":
            replies.put_nowait(value)
            replies.put_nowait(None)

    if not ctx.is_fake_job:
        await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
        identity = (await ctx.wait_for_participant()).identity

    logging.getLogger("arya").setLevel(logging.INFO)
    async with aclosing(build_speech(settings)) as models, Call.start() as call:
        pipeline = VoiceInput(call, models, settings, report)
        report("provider", "Sarvam streaming" if models.primary else "Groq Whisper (VAD segments)")
        async with asyncio.TaskGroup() as tasks:
            sender = tasks.create_task(send_replies(ctx, identity, replies)) if identity else None
            try:
                await run_input(pipeline, ctx.room, identity)
            finally:
                if sender:
                    sender.cancel()
    ctx.shutdown("Voice session ended")


if __name__ == "__main__":
    cli.run_app(server)
