from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, RoomType, TableType
from app.schemas.booking import CreateRoom, CreateTable, Reservation
from .availability_service import meal_period, occupancy, room_option, stay_period, table_option
from .context import IST, ToolError, confirmation
from .hotel_service import hotel

Request = CreateRoom | CreateTable
Inventory = RoomType | TableType


@dataclass(frozen=True)
class Quote:
    start: datetime
    end: datetime
    amount: Decimal


def details(row: Booking) -> dict:
    """Expose local times and booking details without customer contact fields."""
    result = Reservation.model_validate(row)
    result.start_time = result.start_time.astimezone(IST)
    result.end_time = result.end_time.astimezone(IST)
    return result.model_dump(exclude_none=True)


async def lock_inventory(db: AsyncSession, request: Request,
                         previous: UUID | None = None) -> Inventory:
    """Serialize competing writers, locking both categories in UUID order for moves."""
    if isinstance(request, CreateRoom):
        model, target = RoomType, request.room_type_id
    else:
        model, target = TableType, request.table_type_id
    keys = {target, previous} if previous else {target}
    query = select(model).where(model.id.in_(keys)).order_by(model.id).with_for_update()
    rows = {r.id: r for r in await db.scalars(query)}
    if rows.keys() != keys:
        raise ToolError("INVENTORY_NOT_FOUND", "Unknown inventory category.")
    return rows[target]


async def quote(db: AsyncSession, request: Request, row: Inventory,
                exclude: UUID | None = None) -> Quote:
    """Reprice and recheck occupancy only after acquiring inventory locks."""
    if request.guest_count > row.capacity * request.quantity:
        raise ToolError("CAPACITY_EXCEEDED", "The requested party exceeds capacity.")
    h = await hotel(db)
    if isinstance(request, CreateRoom) and isinstance(row, RoomType):
        start, end = stay_period(h, request)
        events = await occupancy(db, [row.id], start, end, rooms=True, exclude=exclude)
        option = room_option(row, request, events[row.id])
        if option.available_count < request.quantity:
            raise ToolError("ROOM_UNAVAILABLE", "Insufficient rooms for the full stay.")
        amount = option.total_amount
    elif isinstance(request, CreateTable) and isinstance(row, TableType):
        start, _, closing = meal_period(h, request)
        end = start + timedelta(minutes=row.reservation_duration_minutes)
        if end > closing:
            raise ToolError("OUTSIDE_OPERATING_HOURS", "The meal would end after closing.")
        events = await occupancy(db, [row.id], start, end, rooms=False, exclude=exclude)
        if table_option(row, request, events[row.id], start).available_count < request.quantity:
            raise ToolError("TABLE_UNAVAILABLE", "Insufficient tables for the full reservation.")
        amount = Decimal(str(h.additional_information["table_reservation_fee"])) * request.quantity
    else:
        raise ToolError("INVALID_INPUT", "The inventory does not match the booking type.")
    return Quote(start, end, amount.quantize(Decimal("0.01")))


async def create(db: AsyncSession, request: Request) -> dict:
    """Use a trusted per-action UUID as the durable retry key and primary key."""
    key = confirmation(request)
    row = await lock_inventory(db, request)
    kind = "room" if isinstance(request, CreateRoom) else "table"
    fingerprint = uuid5(key, request.model_dump_json()).hex[:16].upper()
    reference = f"{kind.upper()}-{fingerprint}"
    existing = await db.get(Booking, key)
    if existing:
        if existing.booking_reference != reference or existing.customer_phone != request.customer_phone:
            raise ToolError("REQUEST_CONFLICT", "Use a new confirmation for changed details.")
        return {"booking": details(existing), "duplicate": True}
    price = await quote(db, request, row)
    booking = Booking(
        id=key, booking_reference=reference, booking_type=kind,
        customer_name=request.customer_name, customer_phone=request.customer_phone,
        room_type_id=row.id if kind == "room" else None,
        table_type_id=row.id if kind == "table" else None,
        quantity=request.quantity, guest_count=request.guest_count,
        start_time=price.start, end_time=price.end, total_amount=price.amount, status="confirmed",
    )
    db.add(booking)
    await db.flush()
    return {"booking": details(booking), "duplicate": False}
