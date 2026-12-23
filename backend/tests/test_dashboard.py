from uuid import uuid4

import httpx2 as httpx
import pytest
from livekit import api
from pydantic import SecretStr

from app.core.config import settings
from app.db.session import Session
from app.main import app
from app.models import Booking, CallbackRequest
from scripts.seed import fixtures

pytestmark = pytest.mark.asyncio


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_dashboard_is_private_and_paginated(day, monkeypatch):
    key = uuid4().hex
    monkeypatch.setattr(settings, "dashboard_key", SecretStr(key))
    async with Session.begin() as db:
        for model in (Booking, CallbackRequest):
            db.add_all(model(**row) for row in fixtures(day)[model])
    async with client() as c:
        hotel = (await c.get("/api/hotel")).json()
        assert len(hotel["room_types"]) == len(hotel["table_types"]) == 4
        assert "Sahyadri" in hotel["hotel"]["name"]
        for path in ("/api/bookings", "/api/callbacks"):
            assert (await c.get(path)).status_code == 401
        c.headers["Authorization"] = "Bearer " + key
        result = await c.get("/api/bookings?kind=table&size=3&page=2")
        assert result.json()["total"] == 15 and len(result.json()["items"]) == 3
        assert "no-store" in result.headers["cache-control"]
        match = (await c.get("/api/bookings?q=room-0001")).json()
        assert match["total"] == 1 and match["items"][0]["category"] == "Standard Room"
        assert (await c.get("/api/callbacks?status=pending")).json()["total"] == 4
        assert (await c.get("/api/bookings?size=500")).status_code == 422
        monkeypatch.setattr(settings, "dashboard_key", SecretStr(""))
        assert (await c.get("/api/bookings")).status_code == 401


async def test_room_grants_and_dispatch(monkeypatch):
    secret = uuid4().hex
    monkeypatch.setattr(settings, "livekit_url", "wss://test.invalid")
    monkeypatch.setattr(settings, "livekit_api_key", SecretStr("test"))
    monkeypatch.setattr(settings, "livekit_api_secret", SecretStr(secret))
    async with client() as c:
        assert (await c.post("/api/token")).status_code == 403
        c.headers["X-Arya-Call"] = "start"
        tokens = [(await c.post("/api/token")).json()["token"] for _ in range(2)]
        a, b = [api.TokenVerifier("test", secret).verify(token) for token in tokens]
        assert a.video.room != b.video.room and a.identity != b.identity
        assert a.video.can_publish_sources == ["microphone"] and not a.video.can_publish_data
        assert a.room_config.agents[0].agent_name == settings.livekit_agent_name
        assert not a.video.room_admin and a.room_config.max_participants == 2
