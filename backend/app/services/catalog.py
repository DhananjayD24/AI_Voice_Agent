"""Read the manually published public snapshot. There is no database fallback."""
import asyncio
import json
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.schemas.hotel import Hotel, Room, Table
from .context import ToolError

PATH = Path(__file__).resolve().parents[2] / "data" / "catalog" / "hotel.json"


class Catalog(BaseModel):
    hotel: Hotel
    room_types: list[Room]
    table_types: list[Table]


render_snapshot: Catalog | None = None


def assignment_snapshot() -> Catalog:
    """Build only the published assignment fields, without running the database seed."""
    from scripts.seed import DATA, stable_id

    data = json.loads(DATA.read_text(encoding="utf-8"))
    for key in ("room_types", "table_types"):
        for row in data[key]:
            row["id"] = stable_id(row["name"])
    return Catalog.model_validate(data)


async def read() -> Catalog:
    # Open each time so an atomic replacement is immediately visible to every job.
    try:
        return Catalog.model_validate_json(await asyncio.to_thread(PATH.read_bytes))
    except (OSError, ValidationError) as exc:
        if render_snapshot is not None:
            return render_snapshot.model_copy(deep=True)
        raise ToolError("CATALOG_UNAVAILABLE", "Hotel information is temporarily unavailable.") from exc
