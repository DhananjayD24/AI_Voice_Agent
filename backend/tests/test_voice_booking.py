import asyncio
from unittest.mock import Mock

import pytest
from sqlalchemy import func, select, update

from app.agent.providers import Providers
from app.agent.review import decision
from app.agent.session import Call
from app.db.session import Session
from app.models import Booking, RoomType
from app.speech.pipeline import VoiceInput
from .test_booking import stay, meal
from .test_conversation import tool, turn
from .test_providers import Script
from .test_speech import config

pytestmark = pytest.mark.asyncio


async def count():
    async with Session() as db:
        return await db.scalar(select(func.count()).select_from(Booking))


async def respond(call, text, played=True):
    output = []
    pipeline = VoiceInput(call, Mock(), config(), lambda k, v: output.append(v) if k == "response" else None)
    if played and call.review:
        pipeline._consent = call.review.request_id
    pipeline._results.put_nowait((0, asyncio.create_task(asyncio.sleep(0, result=text))))
    pipeline._results.put_nowait(None)
    await pipeline._respond()
    return "".join(output)


@pytest.mark.parametrize("factory,name,approval", [
    (stay, "create_room_booking", "Yes, confirm."),
    (meal, "create_table_booking", "हाँ जी।"),
])
async def test_direct_voice_booking(day, factory, name, approval):
    request = factory(day)
    action = tool(name, **request.model_dump(mode="json"))
    model = Script("groq", [action], ["No other changes."])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Resort")
        summary = await turn(call, "Book it for me")
        assert request.customer_name in summary and len(summary.split()) < 24
        assert "OTP" not in summary and not await count()
        result = await respond(call, approval)
        assert "confirmed" in result and "Reference:" in result
        assert not call.review and not call.state.verified_phone
        assert len(model.requests) == 1
        await respond(call, approval)
        assert await count() == 1


@pytest.mark.parametrize("reply,played", [("No", True), ("yes", False), ("Yes, but change the dates", True)])
async def test_no_write_on_decline_interruption_or_correction(day, reply, played):
    action = tool("create_room_booking", **stay(day).model_dump(mode="json"))
    async with Call(Providers([Script("groq", [action], ["Which dates?"])], 2)) as call:
        call.open_voice("Resort")
        await turn(call, "Reserve the room")
        assert call.review
        await respond(call, reply, played)
        assert not await count()
        if played:
            assert not call.state.pending
        else:
            assert call.review and not call.played_review


async def test_price_change_blocks_approval(day):
    request = stay(day)
    action = tool("create_room_booking", **request.model_dump(mode="json"))
    async with Call(Providers([Script("groq", [action])], 2)) as call:
        call.open_voice("Resort")
        assert "18,000" in await turn(call, "Book the villa")
        async with Session.begin() as db:
            await db.execute(update(RoomType).where(RoomType.id == request.room_type_id)
                             .values(rate_per_night=10500))
        assert "price changed" in await respond(call, "Yes")
        assert not await count()


async def test_consent_phrases_are_whole_turns():
    for phrase in ("Haan, confirm kar do", "हाँ कर दो", "हाँ जी कंफर्म कर दो", "Haan ji confirm kar do",
                   "Yes, go ahead and book it", "Confirm it please"):
        assert decision(phrase) == "approve"
    for text in ("maybe", "yes don't book", "no, yes", "yes but wait", "ok"):
        assert decision(text) is None


@pytest.mark.parametrize("kind,factory", [("room", stay), ("table", meal)])
async def test_contact_collection_to_confirmed_row(kind, factory, day):
    request = factory(day)
    fields = request.model_dump(mode="json")
    key = kind + "_type_id"
    availability = {k: v for k, v in fields.items() if k not in (key, "customer_name", "customer_phone")}
    availability[kind + "_type"] = "Luxury Villa" if kind == "room" else "Family Table"
    if kind == "table":
        fields["reservation_time"] = "13:00"
    model = Script("groq",
                   [tool("check_" + kind + "_availability", **availability)],
                   ["What is your name?"], ["Your phone number?"])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Resort")
        assert "name" in await respond(call, "Reserve a " + kind)
        assert "phone" in await respond(call, request.customer_name)
        response = await respond(call, request.customer_phone)
        assert call.review and response == call.review.message
        assert call.state.pending.request == request
        assert await count() == 0
        confirmed = await respond(call, "Yes, go ahead and book it" if kind == "room" else "हाँ जी कंफर्म कर दो")
        async with Session() as db:
            row = (await db.scalars(select(Booking))).one()
            assert row.booking_reference in confirmed
            assert row.booking_type == kind and row.status == "confirmed"
            assert getattr(row, key) == getattr(request, key)
            assert row.customer_phone == request.customer_phone
        assert len(model.requests) == 3
