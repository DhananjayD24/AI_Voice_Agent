import asyncio
from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.schemas.booking import Cancel, CreateRoom, CreateTable, Modify
from app.services.context import ExecutionContext, IST, trusted
from app.tools.booking_tools import (
    cancel_booking, create_room_booking, create_table_booking, get_bookings_by_phone, modify_booking,
)
from app.tools.hotel_tools import get_cancellation_policy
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


async def book(request):
    tool = create_room_booking if isinstance(request, CreateRoom) else create_table_booking
    result = await approved(tool, request)
    return result["data"]["booking"]["booking_reference"]


async def test_verified_lookup(day):
    later = await book(meal(day + timedelta(days=3)))
    earlier = await book(stay(day))
    await book(stay(day, customer_phone="+919000000001"))
    assert (await get_bookings_by_phone(PHONE))["error_code"] == "VERIFICATION_REQUIRED"
    with trusted(ExecutionContext(verified_phone="+91 " + PHONE)):
        result = await get_bookings_by_phone("98765-43210")
        assert [b["booking_reference"] for b in result["data"]["bookings"]] == [earlier, later]
        assert len((await get_bookings_by_phone(PHONE, "room", "confirmed"))["data"]["bookings"]) == 1
        assert not (await get_bookings_by_phone(PHONE, status="cancelled"))["data"]["bookings"]
        assert not (await get_bookings_by_phone("9000000001"))["success"]
        assert (await cancel_booking(earlier, PHONE))["error_code"] == "CONFIRMATION_REQUIRED"
    with trusted(ExecutionContext(verified_phone="9000000001")):
        assert (await get_cancellation_policy("room", earlier))["error_code"] == "BOOKING_NOT_FOUND"
        assert (await cancel_booking(earlier, "9000000001"))["error_code"] == "BOOKING_NOT_FOUND"


@pytest.mark.parametrize("hours,refund", [(48, 18000), (24, 9000), (23, 0)])
async def test_refund_boundaries(day, monkeypatch, hours, refund):
    reference = await book(stay(day))
    instant = datetime.combine(day, time(12), IST) - timedelta(hours=hours)
    monkeypatch.setattr("app.services.hotel_service.now", lambda: instant)
    with trusted(ExecutionContext(verified_phone=PHONE)):
        terms = await get_cancellation_policy("room", reference)
        assert Decimal(terms["data"]["estimated_refund"]) == refund
        assert (await get_bookings_by_phone(PHONE, status="confirmed"))["data"]["bookings"]
    action = Cancel(booking_reference=reference, customer_phone=PHONE)
    result = await approved(cancel_booking, action)
    assert Decimal(result["data"]["estimated_refund"]) == refund
    assert result["data"]["booking"]["status"] == "cancelled"
    assert (await approved(cancel_booking, action))["error_code"] == "BOOKING_ALREADY_CANCELLED"
    change = Modify(**action.model_dump(), new_guest_count=4)
    assert (await approved(modify_booking, change))["error_code"] == "MODIFICATION_NOT_ALLOWED"


async def test_move_and_failed_change(day):
    reference = await book(stay(day, quantity=3))
    target = dict(booking_reference=reference, customer_phone=PHONE)
    with trusted(ExecutionContext(verified_phone=PHONE)):
        assert (await modify_booking(**target, new_guest_count=2))["error_code"] == "CONFIRMATION_REQUIRED"
    result = await approved(modify_booking, Modify(**target, new_guest_count=2))
    assert result["success"] and Decimal(result["data"]["price_difference"]) == 0
    await book(stay(day, room_type_id=stable_id("Standard Room"), quantity=10))
    failed = await approved(modify_booking, Modify(**target, new_room_type_id=stable_id("Standard Room")))
    assert failed["error_code"] == "ROOM_UNAVAILABLE"
    with trusted(ExecutionContext(verified_phone=PHONE)):
        rows = (await get_bookings_by_phone(PHONE))["data"]["bookings"]
        assert result["data"]["booking"] in rows
    updated = await approved(modify_booking, Modify(
        **target, new_room_type_id=stable_id("Deluxe Room"), new_check_out=day + timedelta(days=3)))
    assert Decimal(updated["data"]["price_difference"]) == -22500
    assert updated["data"]["booking"]["quantity"] == 3
    assert updated["data"]["booking"]["guest_count"] == 2


async def test_change_table_and_late_cancellation(day, monkeypatch):
    reference = await book(meal(day))
    target = dict(booking_reference=reference, customer_phone=PHONE)
    wrong = await approved(modify_booking, Modify(**target, new_check_in=day))
    assert wrong["error_code"] == "INVALID_INPUT"
    updated = await approved(modify_booking, Modify(**target, new_reservation_time=time(17)))
    assert "T17:00" in updated["data"]["booking"]["start_time"]
    monkeypatch.setattr("app.services.hotel_service.now", lambda: datetime.combine(day, time(16), IST))
    assert (await approved(cancel_booking, Cancel(**target)))["error_code"] == "CONTACT_RECEPTION"


async def test_completed_booking(day):
    from app.db.session import Session
    from app.models import Booking
    from sqlalchemy import update

    reference = await book(meal(day))
    async with Session.begin() as db:
        await db.execute(update(Booking).values(status="completed"))
    request = Cancel(booking_reference=reference, customer_phone=PHONE)
    assert (await approved(cancel_booking, request))["error_code"] == "CANCELLATION_NOT_ALLOWED"
