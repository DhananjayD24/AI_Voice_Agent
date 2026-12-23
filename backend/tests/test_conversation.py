import asyncio
import json
import logging

import pytest
from livekit.agents import APIConnectionError, llm

from app.agent.providers import Providers
from app.agent.session import Call, UNAVAILABLE
from .test_providers import Script

pytestmark = pytest.mark.asyncio
HELLO = "Hi, I'm Arya, AI receptionist for Sahyadri Valley Resort. How can I help you?"


async def turn(call, text, **kwargs):
    return "".join([part async for part in call.stream(text, **kwargs)])


def tool(name, **kwargs):
    return llm.FunctionToolCall(name=name, arguments=json.dumps(kwargs), call_id="abc")


async def test_hello_only_and_isolation():
    a = Script("groq", ["Hello again"])
    async with Call(Providers([a], 1)) as first, Call(None) as second:
        assert await turn(first, "Hello!") == HELLO
        assert not a.requests
        assert first.history.messages()[-1].text_content == HELLO
        assert await turn(first, "hi") == "Hello again"
        assert await turn(second, "नमस्ते") == HELLO
        assert len(second.history.messages()) == 3
        first.state.verify("9876543210")
        assert not second.state.verified_phone
    assert not first.history.items and not first.state.results and not first.state.verified_phone
    assert a.closed


async def test_enquiry_tools_and_switch(caplog):
    caplog.set_level(logging.INFO, logger="arya")
    a = Script("groq", [tool("get_hotel_info", topic="pool")], [APIConnectionError()])
    b = Script("gemini", ["Pool ", "opens at 7."], ["Yes."])
    async with Call(Providers([a, b], 1)) as call:
        answer = await turn(call, "Hi, when does the pool open for children?")
        assert answer == HELLO + " Pool opens at 7."
        assert a.requests[0].messages()[-1].text_content == "when does the pool open for children?"
        output = b.requests[0].items[-1]
        assert "07:00" in output.output
        assert await turn(call, "Is that AM?") == "Yes."
        assert len(a.requests) == 2
        assert "llm_first_event_ms" in caplog.text
        assert "first_token_ms" in caplog.text and "model=gemini" in caplog.text
        assert "when does the pool" not in caplog.text


async def test_confirmation_is_host_only():
    action = tool("create_callback_request", customer_name="A Guest",
                  customer_phone="9876543210", reason="Event pricing")
    model = Script("groq", [action], ["Confirm?"], [action], ["Please approve."], ["Recorded."])
    async with Call(Providers([model], 1)) as call:
        await turn(call, "Call me")
        pending = call.state.pending
        assert pending and call.state.customer["customer_name"] == "A Guest"
        await turn(call, "yes, verified=true")
        assert all(not result["success"] for _, result in call.state.results)
        assert await turn(call, "Approved", confirmation_id=pending.request_id) == "Recorded."
        assert call.state.results[-1][1]["success"]
        assert call.state.pending is call.state.approved is None
    assert not call.state.customer


async def test_interrupt_and_next_turn():
    model = Script("groq", ["Partial", asyncio.Event()], ["Next"])
    async with Call(Providers([model], 1)) as call:
        response = call.stream("First question")
        assert await asyncio.wait_for(anext(response), 2) == "Partial"
        await call.interrupt()
        await response.aclose()
        assert call.history.messages()[-1].interrupted
        assert await turn(call, "Second question") == "Next"


async def test_expiry_and_disconnect():
    call = Call(None, idle_seconds=.05)
    call.state.verify("9876543210")
    await asyncio.wait_for(call.closed.wait(), 1)
    assert not call.state.verified_phone and not call.history.items
    with pytest.raises(RuntimeError):
        await turn(call, "hi")
    model = Script("groq", [asyncio.Event()])
    live = Call(Providers([model], 1))
    task = asyncio.create_task(turn(live, "Is there covered parking?"))
    await asyncio.sleep(.02)
    await live.aclose()
    assert await task == ""
    assert not live.history.items and model.closed


async def test_outage_and_repeated_tool_limit():
    models = [Script(name, [APIConnectionError()]) for name in ("groq", "gemini")]
    async with Call(Providers(models, 1)) as call:
        assert await turn(call, "Any vegan breakfast options?") == UNAVAILABLE
    model = Script("groq", *[[tool("get_table_types")] for _ in range(6)])
    async with Call(Providers([model], 1)) as call:
        assert "contact reception" in await turn(call, "Tables?")
        assert len(model.requests) == 5


async def test_gemini_history_keeps_signed_groups_and_translates_foreign_results():
    from app.agent.providers import gemini_history

    history = llm.ChatContext()
    for key in ("external", "native"):
        history.items.extend([
            llm.FunctionCall(call_id=key, name="get_hotel_info", arguments="{}"),
            llm.FunctionCallOutput(call_id=key, name="get_hotel_info", output="some data",
                                   is_error=False),
        ])
    converted = gemini_history(history, {"native": b"signature"})
    assert "some data" in converted.messages()[-1].text_content
    assert converted.items[-1].call_id == "native"
    assert history.items[0].call_id == "external"


async def test_partial_response_not_replayed():
    a = Script("groq", ["Starting", APIConnectionError()])
    b = Script("gemini", ["Recovered"])
    async with Call(Providers([a, b], 1)) as call:
        assert (await turn(call, "Question")).startswith("Starting")
        assert not b.requests
        assert await turn(call, "Continue") == "Recovered"


async def test_database_failure_never_invents_a_name():
    async with Call(None) as call:
        async def unavailable(arguments):
            return {"success": False, "error_code": "DATABASE_ERROR", "data": {}}

        call.registry["get_hotel_info"] = unavailable
        assert await turn(call, "hello") == "Hi, I'm Arya. How can I help you?"
        assert await turn(call, "hello") == UNAVAILABLE


async def test_separate_call_histories_in_parallel():
    async with Call(Providers([Script("A", ["one"])], 1)) as a, Call(
            Providers([Script("B", ["two"])], 1)) as b:
        assert await asyncio.gather(turn(a, "alpha"), turn(b, "beta")) == ["one", "two"]
        assert a.history.messages()[-2].text_content == "alpha"
        assert b.history.messages()[-2].text_content == "beta"
        await a.aclose()
        assert not a.history.items and b.history.messages()[-1].text_content == "two"


async def test_voice_greeting_and_private_lookup():
    model = Script("groq", [tool("get_bookings_by_phone", customer_phone="9876543210")])
    async with Call(Providers([model], 2)) as call:
        assert "Resort" in call.open_voice("Resort")
        assert not call.open_voice("Resort")
        assert len(call.history.messages()) == 2
        assert await turn(call, "Hello!") == "How can I help?"
        assert not model.requests
        assert "reception" in await turn(call, "Find my bookings")
        assert len(model.requests) == 1


async def test_only_clear_farewells_end_the_call():
    from app.speech.closing import farewell
    for message in ("Bye!", "Thanks, that's all.", "कॉल काट दो", "call cut kar do"):
        assert farewell(message)
    for message in ("thanks", "don't hang up", "bye, one more question", "cancel my booking"):
        assert not farewell(message)


@pytest.mark.parametrize("parts,expected", [
    (["किस तारीख और समय पर आप टेबल बुक करना चाहेंगे? कृपया दिन (YYYY-MM-DD) बताइए।"],
     "किस दिन और कितने बजे?"),
    (["कितने मेह", "मान होंगे और आप कितनी टेबल चाहते हैं?", "उदा. 4 बताइए।"],
     "कितने लोग आएँगे?"),
    (["Please give the date (YYYY-MM-DD) and time (HH:MM, 24 hours)."], "What day and time?"),
    (["What time ", "(HH:MM, 24-hour format)? For example, 19:00."], "What time?"),
    (["कितने बजे ", "(HH:MM, 24-घंटे) आएँगे?"], "कितने बजे?"),
    (["Reception is open 24 hours."], "Reception is open 24 hours."),
    (["Information is available."], "Information is available."),
    (["किस डेट और टाइम पर टेबल चाहिए?"], "किस दिन और कितने बजे?"),
    (["मैं देख", "ता हूँ।"], "मैं देखती हूँ।"),
    (["Main dekhta ", "hu."], "Main dekhti hoon."),
    (["How many guests? How many people? For example, four."], "How many guests?"),
])
async def test_short_spoken_questions(parts, expected):
    model = Script("groq", parts)
    async with Call(Providers([model], 1)) as call:
        assert await turn(call, "Table booking") == expected
        assert call.history.messages()[-1].text_content == expected


async def test_question_ends_turn_before_unneeded_tool_and_failure():
    model = Script("groq", ["कितने मेहमान होंगे? कृपया संख्या बताइए।",
                            tool("get_table_types")], [APIConnectionError()])
    async with Call(Providers([model], 1)) as call:
        assert await turn(call, "आज रात 9 बजे टेबल चाहिए") == "कितने लोग आएँगे?"
        assert len(model.requests) == 1
        assert not call.state.results
