from datetime import date, time
from uuid import UUID

from app.schemas.booking import CreateRoom, CreateTable
from app.services import booking_service as service
from .runner import Result, tool


@tool(CreateRoom, service.create, "Room booking recorded.")
async def create_room_booking(customer_name: str, customer_phone: str, room_type_id: UUID,
                              check_in: date, check_out: date, guest_count: int,
                              quantity: int = 1) -> Result:
    """Reserve a room category for an approved guest, mobile, dates and party size.
    Guest count covers all units. Checkout is exclusive.
    """
    ...


@tool(CreateTable, service.create, "Table booking recorded.")
async def create_table_booking(customer_name: str, customer_phone: str, table_type_id: UUID,
                               reservation_date: date, reservation_time: time,
                               guest_count: int, quantity: int = 1) -> Result:
    """Reserve tables for an approved name, mobile, category and local meal time.
    Guest count covers all tables.
    """
    ...
