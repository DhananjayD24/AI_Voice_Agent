import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.db.session import Session
from app.models import HotelInfo, RoomType
from app.services import catalog
from app.services.booking_service import preview
from app.tools.hotel_tools import (
    get_hotel_info, get_cancellation_policy, get_room_types, get_table_types,
)
from .test_booking import stay
from .test_dashboard import client

pytestmark = pytest.mark.asyncio


async def test_catalog_shared_across_filters_api_and_concurrent_calls(monkeypatch):
    loader = AsyncMock(wraps=catalog.load)
    monkeypatch.setattr(catalog, "load", loader)
    answers = await asyncio.gather(get_hotel_info("wifi"), get_room_types(room_type="VILLA"),
                                   get_table_types(7), get_cancellation_policy("room"))
    assert all(a["success"] for a in answers)
    assert len(answers[1]["data"]["room_types"]) == 1
    assert len(answers[2]["data"]["table_types"]) == 1
    async with client() as c:
        assert len((await c.get("/api/hotel")).json()["room_types"]) == 4
    assert (await get_room_types(room_type="%"))["data"]["room_types"] == []
    assert not (await get_hotel_info("unknown"))["success"]
    loader.assert_awaited_once()


async def test_copy_isolation_refresh_and_live_quote(day, monkeypatch):
    now = 1000
    monkeypatch.setattr(catalog, "monotonic", lambda: now)
    async with Session() as db:
        copy = await catalog.cache.read(db)
        copy.hotel.amenities.clear()
        copy.room_types.clear()
    request = stay(day)
    async with Session.begin() as db:
        await db.execute(update(RoomType).where(RoomType.id == request.room_type_id)
                         .values(rate_per_night=10500))
        await db.execute(update(HotelInfo).values(name="New name"))
    assert (await get_hotel_info("wifi"))["success"]
    assert (await get_hotel_info("name"))["data"]["name"] != "New name"
    assert float((await get_room_types(room_type="Villa"))["data"]["room_types"][0]["rate_per_night"]) == 9000
    async with Session() as db:
        assert (await preview(db, request))[1] == 21000
    now += settings.catalog_ttl_seconds
    assert (await get_hotel_info("name"))["data"]["name"] == "New name"
    assert float((await get_room_types(room_type="Villa"))["data"]["room_types"][0]["rate_per_night"]) == 10500


async def test_failed_load_not_cached_and_zero_ttl(monkeypatch):
    original = catalog.load
    monkeypatch.setattr(catalog, "load", AsyncMock(side_effect=RuntimeError))
    assert (await get_table_types())["error_code"] == "DATABASE_ERROR"
    loader = AsyncMock(wraps=original)
    monkeypatch.setattr(catalog, "load", loader)
    monkeypatch.setattr(settings, "catalog_ttl_seconds", 0)
    assert (await get_table_types())["success"]
    assert (await get_room_types())["success"]
    assert loader.await_count == 2


async def test_worker_reuses_api_lifetime_then_falls_back(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    async with client() as c:
        response = await c.get("/api/hotel")
    assert 0 < int(response.headers[catalog.TTL_HEADER]) <= 300000
    payload = response.json()
    requests = 0

    async def serve(request):
        nonlocal requests
        requests += 1
        assert not request.query and "Authorization" not in request.headers
        return web.json_response(payload, headers={catalog.TTL_HEADER: "2000"})

    app = web.Application()
    app.router.add_get("/api/hotel", serve)
    loader = AsyncMock(wraps=catalog.load)
    monkeypatch.setattr(catalog, "load", loader)
    clock = 1000
    monkeypatch.setattr(catalog, "monotonic", lambda: clock)
    async with Session() as db:
        worker = catalog.CatalogCache()
        async with TestServer(app) as server:
            monkeypatch.setattr(settings, "catalog_api_url", str(server.make_url("/api/hotel")))
            for cache in (worker, worker, catalog.CatalogCache()):
                assert (await cache.read(db)).hotel.name == payload["hotel"]["name"]
                assert cache.expires == 1002
            assert requests == 2
            loader.assert_not_awaited()
        clock += 2
        assert (await worker.read(db)).room_types
        loader.assert_awaited_once()
