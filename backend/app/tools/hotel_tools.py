from decimal import Decimal

from app.schemas.common import Kind
from app.schemas.hotel import Policy, Rooms, Tables, Topic
from app.services import hotel_service as service
from .runner import Result, tool


@tool(Topic, service.info, "Hotel information retrieved.", database=False)
async def get_hotel_info(topic: str | None = None) -> Result:
    """Request a stored topic such as pool, contact or FAQ, or omit for all details."""
    ...


@tool(Rooms, service.rooms, "Room categories retrieved. Counts are total inventory.", database=False)
async def get_room_types(guest_count: int | None = None,
                         max_price_per_night: Decimal | None = None,
                         room_type: str | None = None) -> Result:
    """Filter by guests per room, nightly budget per room and partial category name."""
    ...


@tool(Tables, service.tables, "Table categories retrieved. Counts are total inventory.", database=False)
async def get_table_types(guest_count: int | None = None) -> Result:
    """List table types seating at least guest_count people per table."""
    ...


@tool(Policy, service.policy, "Cancellation terms retrieved. No booking was changed.",
      database=lambda request: bool(request.booking_reference))
async def get_cancellation_policy(booking_type: Kind, booking_reference: str | None = None) -> Result:
    """Read room or table terms. Include an owned reference for a refund estimate."""
    ...
