import asyncio
from datetime import time, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.schemas.booking import CreateRoom, CreateTable
from app.services.context import ExecutionContext, trusted
from app.tools.booking_tools import create_room_booking, create_table_booking
from scripts.seed import stable_id

pytestmark = pytest.mark.asyncio
PHONE = "9876543210"
CUSTOMER = dict(customer_name="Meera Kale", customer_phone=PHONE)


def stay(day, **changes):
    return CreateRoom(**CUSTOMER, room_type_id=stable_id("Luxury Villa"), check_in=day,
                      check_out=day + timedelta(days=2), guest_count=3).model_copy(update=changes)


def meal(day, **changes):
    return CreateTable(**CUSTOMER, table_type_id=stable_id("Family Table"), reservation_date=day,
                       reservation_time=time(13), guest_count=4).model_copy(update=changes)


async def approved(tool, request, key=None):
    with trusted(ExecutionContext(PHONE, request, key or uuid4())):
        return await tool(**request.model_dump(mode="json"))


async def test_confirmation_bound_to_details(day):
    args = stay(day).model_dump()
    assert (await create_room_booking(**args))["error_code"] == "CONFIRMATION_REQUIRED"
    with trusted(ExecutionContext(PHONE, stay(day), uuid4())):
        assert not (await create_room_booking(**args, total_amount=0))["success"]
        assert not (await create_room_booking(**args, confirmed=True))["success"]
        args["quantity"] = 2
        assert (await create_room_booking(**args))["error_code"] == "CONFIRMATION_REQUIRED"
    assert not (await create_table_booking(**meal(day).model_dump()))["success"]


@pytest.mark.parametrize("tool,factory", [(create_room_booking, stay), (create_table_booking, meal)])
async def test_parallel_retry(tool, factory, day):
    request, key = factory(day), uuid4()
    first, second = await asyncio.gather(*(approved(tool, request, key) for _ in range(2)))
    assert first["data"]["booking"] == second["data"]["booking"]
    assert first["data"]["duplicate"] != second["data"]["duplicate"]
    assert first["data"]["booking"]["status"] == "confirmed"
    amount = 18000 if factory is stay else 0
    assert Decimal(first["data"]["booking"]["total_amount"]) == amount


@pytest.mark.parametrize("tool,factory,units,code", [
    (create_room_booking, stay, 2, "ROOM_UNAVAILABLE"),
    (create_table_booking, meal, 1, "TABLE_UNAVAILABLE"),
])
async def test_race_for_last_unit(day, tool, factory, units, code):
    assert (await approved(tool, factory(day, quantity=units)))["success"]
    results = await asyncio.gather(*(approved(tool, factory(day)) for _ in range(2)))
    assert sorted(r["success"] for r in results) == [False, True]
    assert next(r["error_code"] for r in results if not r["success"]) == code


async def test_invalid_requests(day):
    for request, code in [(meal(day, guest_count=11), "CAPACITY_EXCEEDED"),
                          (meal(day, reservation_time=time(22)), "OUTSIDE_OPERATING_HOURS"),
                          (meal(day, customer_phone="123"), "INVALID_INPUT")]:
        assert (await approved(create_table_booking, request))["error_code"] == code
    assert (await approved(create_room_booking, stay(day, guest_count=7)))["error_code"] == "CAPACITY_EXCEEDED"
