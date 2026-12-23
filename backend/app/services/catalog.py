"""One short-lived snapshot of the single hotel's public, read-only catalog."""
import asyncio
import logging
from pathlib import Path
from time import monotonic

import aiohttp
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import HotelInfo, RoomType, TableType
from app.schemas.hotel import Hotel, Room, Table
from .context import ToolError


PATH = Path(__file__).resolve().parents[2] / "data" / "catalog" / "hotel.json"
log = logging.getLogger("arya.catalog")
TTL_HEADER = "X-Catalog-Remaining-Ms"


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

    async def _refresh(self, db: AsyncSession, origin: bool) -> None:
        ttl = settings.catalog_ttl_seconds
        # A LiveKit job can have its own process. Fetch only public data from
        # the shared API. Never renew a nearly expired snapshot for another TTL.
        if settings.catalog_api_url and not origin and ttl:
            started = monotonic()
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1)) as http:
                    async with http.get(settings.catalog_api_url, allow_redirects=False) as response:
                        response.raise_for_status()
                        remaining = int(response.headers.get(TTL_HEADER, "0")) / 1000
                        snapshot = Catalog.model_validate(await response.json())
                self._snapshot = snapshot
                self.expires = started + min(ttl, max(0, remaining))
                log.info("catalog_loaded source=api")
                return
            except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
                log.warning("catalog_fallback reason=%s", type(exc).__name__)
        self._snapshot = await load(db)
        self.expires = monotonic() + ttl
        log.info("catalog_loaded source=database")

    async def read(self, db: AsyncSession, *, origin: bool = False) -> Catalog:
        # Cache only a complete, validated snapshot. No sessions or ORM rows
        # survive a request. Concurrent misses reuse the first successful load.
        async with self._lock:
            if self._snapshot is None or monotonic() >= self.expires:
                await self._refresh(db, origin)
            return self._snapshot.model_copy(deep=True)


cache = CatalogCache()
