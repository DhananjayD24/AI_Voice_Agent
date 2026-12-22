from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.models import Booking
from app.services.context import IST
from app.tools.availability_tools import check_room_availability as rooms
from app.tools.availability_tools import check_table_availability as tables
from scripts.seed import stable_id

pytestmark = pytest.mark.asyncio
DAY = timedelta(days=1)


async def reserve(name, start, end, units, kind="room", status="confirmed"):
    from app.db.session import Session

    async with Session.begin() as db:
        db.add(Booking(booking_reference=str(uuid4()), customer_phone="+919876543210",
                       customer_name="Test Guest", booking_type=kind, guest_count=1,
                       quantity=units, total_amount=0, start_time=start, end_time=end,
                       status=status, **{kind + "_type_id": stable_id(name)}))


async def test_nightly_peak(day):
    start = datetime.combine(day, time(12), IST)
    for i, count in enumerate([4, 7, 5]):
        await reserve("Standard Room", start + i * DAY, start + (i + 1) * DAY, count)
    await reserve("Standard Room", start, start + DAY, 10, status="cancelled")
    result = await rooms(day, day + 3 * DAY, 6, 3, "Standard", Decimal("2000"))
    room, = result["data"]["rooms"]
    assert room["available_count"] == 3 and Decimal(room["total_amount"]) == 18000
    assert (await rooms(day, day + 3 * DAY, 4, 4, "Standard"))["data"]["alternatives"]
    assert (await rooms(day + 3 * DAY, day + 4 * DAY, 1))["data"]["rooms"][0]["available_count"] == 10


async def test_room_limits(day):
    assert (await rooms(day, day, 1))["error_code"] == "INVALID_DATE_RANGE"
    assert not (await rooms(day - 40 * DAY, day, 1))["success"]
    assert (await rooms(day, day + DAY, 3, 1, "Standard"))["error_code"] == "CAPACITY_EXCEEDED"
    assert not (await rooms(day, day + DAY, 1, max_price_per_night=100))["success"]


async def test_table_peak_and_slots(day):
    noon = datetime.combine(day, time(12), IST)
    for offset in (-60, 30):
        start = noon + timedelta(minutes=offset)
        await reserve("Family Table", start, start + timedelta(minutes=90), 1, "table")
    assert (await tables(day, time(12), 8, 1, "Family"))["data"]["tables"][0]["available_count"] == 1
    full = await tables(day, time(12), 16, 2, "Family")
    assert full["error_code"] == "TABLE_UNAVAILABLE" and full["data"]["alternatives"]
    assert (await tables(day, time(14), 16, 2, "Family"))["success"]


async def test_table_boundaries(day):
    assert (await tables(day, time(21, 30), 1))["success"]
    for hour in [7, 22]:
        assert (await tables(day, time(hour), 1))["error_code"] == "OUTSIDE_OPERATING_HOURS"
    assert (await tables(day, time(12), 11))["error_code"] == "CAPACITY_EXCEEDED"
    assert not (await tables(day - 40 * DAY, time(12), 1))["success"]
