"""Manually publish the hotel's public catalog from one read-only DB snapshot."""
import asyncio
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import select, text

from app.db.session import Session, engine
from app.models import HotelInfo, RoomType, TableType
from app.schemas.hotel import Hotel, Room, Table
from app.services import catalog


async def fetch() -> catalog.Catalog:
    async with Session.begin() as db:
        await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        hotel = await db.get(HotelInfo, 1)
        if hotel is None:
            raise ValueError("Missing hotel")
        rooms = await db.scalars(select(RoomType).order_by(RoomType.rate_per_night, RoomType.id))
        tables = await db.scalars(select(TableType).order_by(TableType.capacity, TableType.id))
        return catalog.Catalog(hotel=Hotel.model_validate(hotel),
                               room_types=[Room.model_validate(row) for row in rooms],
                               table_types=[Table.model_validate(row) for row in tables])


def publish(snapshot: catalog.Catalog, path: Path) -> None:
    data = snapshot.model_dump_json(indent=2) + "\n"
    catalog.Catalog.model_validate_json(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".hotel-", delete=False) as output:
            temp = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        # Both containers must be able to read the public file.
        if os.name != "nt":
            temp.chmod(0o644)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


async def main() -> None:
    try:
        snapshot = await fetch()
        publish(snapshot, catalog.PATH)
        print(f"Updated {catalog.PATH} ({len(snapshot.room_types)} room categories, "
              f"{len(snapshot.table_types)} table categories).")
    except Exception as exc:
        raise SystemExit(f"Catalog refresh failed ({type(exc).__name__}). "
                         "Check database access and directory permissions.") from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
