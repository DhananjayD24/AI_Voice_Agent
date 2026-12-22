import json
from decimal import Decimal

import pytest

from app.services.context import ExecutionContext, trusted
from app.tools.hotel_tools import (
    get_cancellation_policy, get_hotel_info, get_room_types, get_table_types,
)

pytestmark = pytest.mark.asyncio


async def test_info():
    assert (await get_hotel_info())["data"]["city"] == "Lonavala"
    assert list((await get_hotel_info("pool"))["data"]) == ["pool"]
    assert (await get_hotel_info("luggage"))["data"]["faq"]
    assert not (await get_hotel_info("unknown"))["success"]


async def test_categories():
    result = await get_room_types(3, Decimal("3500"), "deluxe")
    json.dumps(result)
    room, = result["data"]["room_types"]
    assert room["total_count"] == 8 and "available_count" not in room
    assert not (await get_room_types(max_price_per_night=0))["data"]["room_types"]
    table, = (await get_table_types(7))["data"]["table_types"]
    assert table["capacity"] == 10
    assert not (await get_table_types(True))["success"]


async def test_policy():
    assert (await get_cancellation_policy("room"))["data"]["policy"][0]["refund_percent"] == 100
    assert (await get_cancellation_policy("table", "X"))["error_code"] == "VERIFICATION_REQUIRED"
    with trusted(ExecutionContext(verified_phone="9876543210")):
        assert (await get_cancellation_policy("room", "X"))["error_code"] == "BOOKING_NOT_FOUND"
    assert (await get_cancellation_policy("room", verified=True))["error_code"] == "INVALID_INPUT"
