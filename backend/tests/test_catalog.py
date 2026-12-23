import asyncio
from unittest.mock import patch

import pytest
from sqlalchemy import update

from app.db.session import Session
from app.models import HotelInfo, RoomType
from app.services import catalog
from app.services.booking_service import preview
from app.tools.hotel_tools import (
    get_hotel_info, get_cancellation_policy, get_room_types, get_table_types,
)
from scripts import refresh_catalog
from .test_booking import stay
from .test_dashboard import client

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("stage", ["database_read", "file_publish"])
async def test_render_startup_failure(stage, monkeypatch, caplog):
    from app.main import app, lifespan

    snapshot = await refresh_catalog.fetch()
    bundled = catalog.assignment_snapshot()
    assert bundled.hotel == snapshot.hotel
    for key in ("room_types", "table_types"):
        assert sorted(getattr(bundled, key), key=lambda r: r.id) == sorted(
            getattr(snapshot, key), key=lambda r: r.id)
    snapshot.hotel.name = "Published property"
    catalog.PATH.unlink()
    monkeypatch.setenv("RENDER", "true")
    with patch.object(refresh_catalog, "fetch", return_value=snapshot) as fetch, \
         patch.object(refresh_catalog, "publish", side_effect=PermissionError("private")):
        if stage == "database_read":
            fetch.side_effect = OSError("private")
        async with lifespan(app), client() as c:
            response = await c.get("/api/hotel")
            assert response.status_code == 200
            expected = bundled if stage == "database_read" else snapshot
            assert response.json() == expected.model_dump(mode="json")
            assert f"stage={stage}" in caplog.text and "private" not in caplog.text
            fetch.assert_awaited_once()
    assert catalog.render_snapshot is None


async def test_public_tools_and_dashboard_never_open_a_database_session():
    with patch.object(Session, "begin", side_effect=AssertionError("Unexpected transaction")), \
         patch("app.api.Session", side_effect=AssertionError("Unexpected API session")):
        answers = await asyncio.gather(get_hotel_info("wifi"), get_room_types(room_type="VILLA"),
                                       get_table_types(7), get_cancellation_policy("room"))
        assert all(a["success"] for a in answers)
        assert len(answers[1]["data"]["room_types"]) == 1
        assert len(answers[2]["data"]["table_types"]) == 1
        async with client() as c:
            assert len((await c.get("/api/hotel")).json()["room_types"]) == 4
        assert (await get_room_types(room_type="%"))["data"]["room_types"] == []
        assert not (await get_hotel_info("unknown"))["success"]


async def test_only_explicit_export_changes_public_data(day):
    original = catalog.PATH.read_bytes()
    request = stay(day)
    async with Session.begin() as db:
        await db.execute(update(RoomType).where(RoomType.id == request.room_type_id)
                         .values(rate_per_night=10500))
        await db.execute(update(HotelInfo).values(name="New name"))
    assert (await get_hotel_info("name"))["data"]["name"] != "New name"
    assert float((await get_room_types(room_type="Villa"))["data"]["room_types"][0]["rate_per_night"]) == 9000
    async with Session() as db:
        assert (await preview(db, request))[1] == 21000
    assert catalog.PATH.read_bytes() == original
    refresh_catalog.publish(await refresh_catalog.fetch(), catalog.PATH)
    assert (await get_hotel_info("name"))["data"]["name"] == "New name"
    assert float((await get_room_types(room_type="Villa"))["data"]["room_types"][0]["rate_per_night"]) == 10500


@pytest.mark.parametrize("damaged", [False, True])
async def test_unreadable_file_never_refetches(damaged):
    if damaged:
        catalog.PATH.write_text("{}", encoding="utf-8")
    else:
        catalog.PATH.unlink()
    with patch.object(Session, "begin", side_effect=AssertionError("Unexpected transaction")):
        for result in (await get_hotel_info(), await get_room_types(), await get_table_types(),
                       await get_cancellation_policy("table")):
            assert result["error_code"] == "CATALOG_UNAVAILABLE"
        async with client() as c:
            assert (await c.get("/api/hotel")).status_code == 503
    assert catalog.PATH.exists() == damaged


async def test_availability_reads_only_live_occupancy(day):
    from datetime import time, timedelta
    from sqlalchemy import event
    from app.db.session import engine
    from app.tools.availability_tools import check_room_availability, check_table_availability

    queries = []

    def record(conn, cursor, statement, *args):
        queries.append(statement.lower())

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        assert (await check_room_availability(day, day + timedelta(days=1), 2))["success"]
        assert (await check_table_availability(day, time(13), 2))["success"]
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)
    assert len(queries) == 2
    assert all("from bookings" in statement for statement in queries)
