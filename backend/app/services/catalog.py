"""One short-lived snapshot of the single hotel's public, read-only catalog."""
import asyncio
from time import monotonic

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import HotelInfo, RoomType, TableType
from app.schemas.hotel import Hotel, Room, Table
from .context import ToolError


class Catalog(BaseModel):
    hotel: Hotel
    room_types: list[Room]
    table_types: list[Table]


async def load(db: AsyncSession) -> Catalog:
    row = await db.get(HotelInfo, 1)
    if row is None:
        raise ToolError("HOTEL_NOT_FOUND", "Hotel information is unavailable.")
    rooms = await db.scalars(select(RoomType).order_by(RoomType.rate_per_night, RoomType.id))
    tables = await db.scalars(select(TableType).order_by(TableType.capacity, TableType.id))
    return Catalog(hotel=Hotel.model_validate(row),
                   room_types=[Room.model_validate(r) for r in rooms],
                   table_types=[Table.model_validate(t) for t in tables])


class CatalogCache:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._snapshot: Catalog | None = None
        self.expires = 0.0

    async def read(self, db: AsyncSession) -> Catalog:
        # Cache only a complete, validated snapshot. No sessions or ORM rows
        # survive a request. Concurrent misses reuse the first successful load.
        async with self._lock:
            if self._snapshot is None or monotonic() >= self.expires:
                self._snapshot = await load(db)
                self.expires = monotonic() + settings.catalog_ttl_seconds
            return self._snapshot.model_copy(deep=True)


cache = CatalogCache()
