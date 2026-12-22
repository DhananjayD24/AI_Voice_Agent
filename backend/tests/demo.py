"""Three scripted provider turns against the disposable Compose test database."""
import asyncio
import logging
import os
from datetime import date

from livekit.agents import APIConnectionError, APIStatusError, llm

from app.agent.providers import Providers
from app.agent.session import Call
from app.models import HotelInfo
from scripts.chat import terminal
from scripts.seed import fixtures
from .test_providers import Script


def demo_call():
    lookup = llm.FunctionToolCall(name="get_hotel_info", arguments='{"topic":"city"}',
                                  call_id="city")
    groq = Script("demo-groq", [APIStatusError("demo", status_code=429)],
                  ["Back on simulated Groq. Type /new to restart or /quit to exit."])
    gemini = Script("demo-gemini", [lookup], ["Simulated Gemini completed the hotel lookup."],
                    ["Still on simulated Gemini."], [APIConnectionError()])
    return Call(Providers([groq, gemini], 2))


async def main():
    if os.getenv("DATABASE_URL") != "postgresql://postgres@pg/tools_test" or os.getenv("APP_ENV") != "test":
        raise SystemExit("Use only the isolated tests/compose.yaml demo.")
    from app.db.session import Session, engine

    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("arya").setLevel(logging.INFO)
    try:
        async with Session.begin() as db:
            if not await db.get(HotelInfo, 1):
                db.add(HotelInfo(**fixtures(date.today())[HotelInfo][0]))
        print("Scripted demo, no external requests. Say hello, then enter three messages. "
              "Use /status between turns to inspect provider selection.")
        await terminal(demo_call)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
