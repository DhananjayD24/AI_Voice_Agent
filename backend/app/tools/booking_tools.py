from datetime import date, time
from uuid import UUID

from app.schemas.booking import Cancel, CreateRoom, CreateTable, Lookup, Modify
from app.schemas.common import Kind, Status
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


@tool(Lookup, service.lookup, "Booking search completed.")
async def get_bookings_by_phone(customer_phone: str, booking_type: Kind | None = None,
                                status: Status | None = None) -> Result:
    """Find a verified mobile's reservations by optional category and status."""
    ...


@tool(Cancel, service.cancel, "Booking cancelled. Any refund shown is an estimate only.")
async def cancel_booking(booking_reference: str, customer_phone: str) -> Result:
    """Cancel an explicitly approved reference owned by this verified mobile."""
    ...


@tool(Modify, service.modify, "Booking updated.")
async def modify_booking(booking_reference: str, customer_phone: str,
                         new_check_in: date | None = None, new_check_out: date | None = None,
                         new_reservation_date: date | None = None,
                         new_reservation_time: time | None = None,
                         new_guest_count: int | None = None, new_quantity: int | None = None,
                         new_room_type_id: UUID | None = None,
                         new_table_type_id: UUID | None = None) -> Result:
    """Change an owned reference. Supply only changed values, in hotel local time.
    Use arrival and checkout for rooms, reservation date and time for tables.
    """
    ...
