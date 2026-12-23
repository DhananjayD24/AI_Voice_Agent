"""Read the manually published public snapshot. There is no database fallback."""
import asyncio
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.schemas.hotel import Hotel, Room, Table
from .context import ToolError

PATH = Path(__file__).resolve().parents[2] / "data" / "catalog" / "hotel.json"


class Catalog(BaseModel):
    hotel: Hotel
    room_types: list[Room]
    table_types: list[Table]


async def read() -> Catalog:
    # Open each time so an atomic replacement is immediately visible to every job.
    try:
        return Catalog.model_validate_json(await asyncio.to_thread(PATH.read_bytes))
    except (OSError, ValidationError) as exc:
        raise ToolError("CATALOG_UNAVAILABLE", "Hotel information is temporarily unavailable.") from exc
