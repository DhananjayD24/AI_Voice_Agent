from datetime import date, time
from decimal import Decimal

from app.schemas.availability import RoomSearch, TableSearch
from app.services import availability_service as service
from .runner import Result, tool


@tool(RoomSearch, service.rooms, "Rooms are available.")
async def check_room_availability(check_in: date, check_out: date, guest_count: int,
                                  quantity: int = 1, room_type: str | None = None,
                                  max_price_per_night: Decimal | None = None) -> Result:
    """Search local arrival to exclusive departure for total guests and units.
    Optional filters are a partial room name and the nightly budget per room.
    """
    ...


@tool(TableSearch, service.tables, "Tables are available.")
async def check_table_availability(reservation_date: date, reservation_time: time,
                                   guest_count: int, quantity: int = 1,
                                   table_type: str | None = None) -> Result:
    """Search by local date and time, total guests, table quantity and partial name."""
    ...
