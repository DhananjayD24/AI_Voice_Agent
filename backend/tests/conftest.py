import os
from datetime import datetime, timedelta

import pytest
import pytest_asyncio

from app.models import HotelInfo, RoomType, TableType
from app.services.context import IST
from scripts.seed import fixtures

pytestmark = pytest.mark.asyncio


@pytest.fixture
def day():
    return datetime.now(IST).date() + timedelta(days=30)


@pytest_asyncio.fixture(autouse=True)
async def isolated_db(request, day, tmp_path, monkeypatch):
    """Use only the disposable Compose database. Never load the developer's URL."""
    if request.module.__name__.endswith(("test_foundation", "test_providers", "test_speech", "test_voice", "test_playback")):
        yield
        return
    if os.getenv("DATABASE_URL") != "postgresql://postgres@pg/tools_test" or os.getenv("APP_ENV") != "test":
        pytest.fail("Use docker compose -f tests/compose.yaml up --build --exit-code-from suite")
    from app.services import catalog
    from scripts import refresh_catalog
    monkeypatch.setattr(catalog, "PATH", tmp_path / "hotel.json")
    from app.db.session import Session, engine
    from sqlalchemy import text

    assert engine.url.host == "pg" and engine.url.database == "tools_test"
    async with Session.begin() as db:
        await db.execute(text("TRUNCATE bookings, callback_requests, room_types, table_types, hotel_info"))
        for model, rows in fixtures(day).items():
            if model in (HotelInfo, RoomType, TableType):
                db.add_all(model(**row) for row in rows)
    refresh_catalog.publish(await refresh_catalog.fetch(), catalog.PATH)
    yield
    await engine.dispose()
