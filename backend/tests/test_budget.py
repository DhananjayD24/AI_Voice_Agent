import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from livekit.agents import APIStatusError, llm

from app.agent.providers import Providers
from app.agent.session import Call, UNAVAILABLE
from app.speech.pipeline import VoiceInput
from .test_conversation import tool, turn
from .test_providers import Script
from .test_speech import config

pytestmark = pytest.mark.asyncio


async def test_faq_language_and_mixed_intent(caplog):
    caplog.set_level(logging.INFO, logger="arya")
    model = Script("groq", ["Which date?"])
    async with Call(Providers([model], 2)) as call:
        assert "Lonavala" in await turn(call, "आपका होटल कहाँ है?")
        assert "12:00 PM" in await turn(call, "What is check-in time?")
        assert "7:00 AM" in await turn(call, "Do you have a pool?")
        assert "8:00 AM" in await turn(call, "Breakfast कब मिलता है?")
        assert "thalis" in await turn(call, "Are vegetarian meals available?")
        assert not model.requests and "llm_calls=0" in caplog.text
        assert await turn(call, "Breakfast and book a table") == "Which date?"
        assert len(model.requests) == 1


async def test_memory_and_selection(day):
    args = dict(guest_count=2, reservation_date=str(day), reservation_time="18:00")
    model = Script("groq", [tool("check_table_availability", **args)], ["Any preferences?"],
                   *[["Anything else?"] for _ in range(8)])
    async with Call(Providers([model], 2)) as call:
        def names(text):
            return {t.info.name for t in call.memory.select(text, call.state, call.registry)}
        assert names("what room types do you offer") == {"get_room_types"}
        assert names("Book a table") == {"check_table_availability", "create_table_booking"}
        await turn(call, "Reserve a table")
        assert names("two") == {"check_table_availability", "create_table_booking"}
        for _ in range(8):
            await turn(call, "Window please")
        assert len(call.history.messages()) <= 9
        assert str(day) in str(model.requests[-1].items)
        assert "table_type_id" not in str(model.requests[-1].items)  # compact name/ID pairs
        assert str(call.memory.searches["table"]["options"][0][1]) in str(model.requests[-1].items)
        assert "create_room_booking" in names("Book a room")
        assert "create_callback_request" in names("Call me")
        assert "create_callback_request" in names("Demo Guest")
    assert not call.memory.searches


async def test_cooldown_and_outage(caplog):
    caplog.set_level(logging.INFO, logger="arya")
    error = APIStatusError("private", status_code=429)
    error.__cause__ = RuntimeError("private")
    error.__cause__.response = SimpleNamespace(headers={"Retry-After": "31"})
    models = [Script("groq", [error], ["Recovered"]), Script("gemini", [APIStatusError("secret", status_code=429)])]
    adapter = Providers(models, 2)
    async with Call(adapter) as call:
        for _ in range(2):
            assert await turn(call, "Any special offers?") == UNAVAILABLE
        assert [len(m.requests) for m in models] == [1, 1]
        assert "cooldown_s=31.0" in caplog.text and "llm_calls=2" in caplog.text
        assert "llm_calls=0" in caplog.text and "private" not in caplog.text
        adapter.blocked[models[0]] = 0
        assert await turn(call, "Current offers?") == "Recovered"


async def test_groq_retry_header_on_loopback(caplog):
    from aiohttp import web
    from livekit.plugins import groq

    async def limited(request):
        return web.json_response({"error": {"message": "sensitive"}}, status=429,
                                 headers={"Retry-After": "45"})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", limited)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        model = groq.LLM(api_key="test", max_retries=0,
                         base_url=f"http://127.0.0.1:{runner.addresses[0][1]}/v1")
        async with Call(Providers([model], 3)) as call:
            assert await turn(call, "Room types?") == UNAVAILABLE
            assert "cooldown_s=45.0" in caplog.text
            assert "sensitive" not in caplog.text
    finally:
        await runner.cleanup()


async def test_usage_logged_once(caplog):
    caplog.set_level(logging.INFO, logger="arya")
    usage = llm.CompletionUsage(prompt_tokens=510, completion_tokens=20, total_tokens=530)
    model = Script("groq", ["Done", usage, usage])
    async with Call(Providers([model], 2)) as call:
        assert await turn(call, "Anything new?") == "Done"
        assert caplog.text.count("input_tokens=510 output_tokens=20") == 1
        assert "llm_calls=1" in caplog.text


async def test_duplicate_endpoint_and_concurrency():
    model = Script("groq", ["Only once"], ["Busy", asyncio.Event()])
    async with Call(Providers([model], 2)) as call:
        voice = VoiceInput(call, Mock(), config(), lambda *args: None)
        for _ in range(2):
            voice._results.put_nowait((0, asyncio.create_task(asyncio.sleep(0, result="Offers?"))))
        voice._results.put_nowait(None)
        await voice._respond()
        assert len(model.requests) == 1
        response = call.stream("Next")
        assert await anext(response) == "Busy"
        with pytest.raises(RuntimeError, match="Interrupt"):
            await turn(call, "Overlap")
        await response.aclose()
        assert len(model.requests) == 2
