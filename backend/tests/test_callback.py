import asyncio
import json
from uuid import uuid4

import pytest

from app.schemas.callback import Callback
from app.services.context import ExecutionContext, trusted
from app.tools.callback_tools import create_callback_request

pytestmark = pytest.mark.asyncio
CONTACT = {"customer_name": "Uma Das", "customer_phone": "9876543210"}


async def submit(reason, key=None):
    request = Callback(**CONTACT, reason=reason)
    with trusted(ExecutionContext(approved=request, request_id=key or uuid4())):
        return await create_callback_request(**CONTACT, reason=reason)


async def test_consent_and_validation():
    for reason in [" ", "12345", "..."]:
        assert (await create_callback_request(**CONTACT, reason=reason))["error_code"] == "INVALID_INPUT"
    result = await create_callback_request(**CONTACT, reason="Wheelchair assistance")
    assert result["error_code"] == "CONFIRMATION_REQUIRED"
    assert not (await create_callback_request(**CONTACT, reason="Event catering", consent=True))["success"]


async def test_pending_deduplication():
    from app.db.session import Session
    from app.models import CallbackRequest
    from sqlalchemy import select

    a, b = await asyncio.gather(submit("Conference  room quote"), submit("conference room quote"))
    json.dumps(a)
    assert a["data"]["callback_request_id"] == b["data"]["callback_request_id"]
    assert a["data"]["duplicate"] != b["data"]["duplicate"]
    assert a["data"]["status"] == "pending"
    async with Session() as db:
        row, = (await db.scalars(select(CallbackRequest))).all()
        assert row.customer_phone == "+919876543210"
    assert not (await submit("Lost luggage"))["data"]["duplicate"]


async def test_retry_and_conflict():
    key = uuid4()
    assert (await submit("Lost camera", key))["success"]
    assert (await submit("Lost camera", key))["data"]["duplicate"]
    assert (await submit("Group catering", key))["error_code"] == "REQUEST_CONFLICT"


async def test_database_failure_rolls_back_and_hides_details(monkeypatch):
    from app.db.session import Session
    from app.models import CallbackRequest
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    original = AsyncSession.flush

    async def interrupted(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        if any(isinstance(row, CallbackRequest) for row in self.identity_map.values()):
            raise RuntimeError("internal detail")

    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "flush", interrupted)
        result = await submit("Speak to reception")
        assert result["error_code"] == "DATABASE_ERROR"
        assert "internal detail" not in json.dumps(result)
    async with Session() as db:
        assert await db.scalar(select(CallbackRequest)) is None
