import pytest
from sqlalchemy import select

from app.agent.providers import Providers
from app.agent.session import Call
from app.db.session import Session
from app.models import CallbackRequest
from .test_conversation import tool
from .test_providers import Script
from .test_voice_booking import respond

pytestmark = pytest.mark.asyncio


def callback(reason="Meeting room quote"):
    return tool("create_callback_request", customer_name="Demo Guest",
                customer_phone="9876543210", reason=reason)


async def rows():
    async with Session() as db:
        return list(await db.scalars(select(CallbackRequest)))


async def test_voice_callback_review_commit_and_duplicate():
    model = Script("groq", [callback()], [callback()])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Hotel")
        summary = await respond(call, "Request a call back for a meeting room")
        assert call.review and "Meeting room quote" in summary and "Demo Guest" in summary
        assert "9876543210" in summary.replace(" ", "")
        key = call.review.request_id
        assert await respond(call, "yes", played=False) == summary
        assert not await rows()
        assert "recorded" in await respond(call, "Yes")
        row, = await rows()
        assert row.id == key and row.status == "pending"
        assert row.customer_name == "Demo Guest" and row.customer_phone == "+919876543210"
        assert row.reason == "Meeting room quote"
        assert not call.review and not call.state.pending
        await respond(call, "Call me back again")
        assert "already" in await respond(call, "Confirm")
        assert len(await rows()) == 1 and len(model.requests) == 2


async def test_offer_acceptance_collects_details_before_consent():
    class Capture(Script):
        def chat(self, *, tools, **kwargs):
            assert "create_callback_request" in [t.info.name for t in tools] or not self.requests
            return super().chat(tools=tools, **kwargs)

    model = Capture("groq", ["Would you like a callback?"], ["What is your name?"],
                    ["Your mobile number?"], [callback()])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Hotel")
        await respond(call, "Meeting room quote please")
        await respond(call, "Yes")
        await respond(call, "Demo Guest")
        await respond(call, "9876543210")
        assert call.review and not await rows()
        await respond(call, "Yes")
        assert len(await rows()) == 1


async def test_callback_decline_and_correction():
    model = Script("groq", [callback()], [callback()], [callback("Event catering")])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Hotel")
        await respond(call, "Request a callback")
        assert "No callback" in await respond(call, "No")
        assert not call.state.pending and not await rows()
        await respond(call, "Call me for a quote")
        old = call.review.request_id
        assert "Event catering" in await respond(call, "Actually about event catering")
        assert call.review.request_id != old and not await rows()
        await respond(call, "हाँ जी")
        row, = await rows()
        assert row.reason == "Event catering" and row.id != old
