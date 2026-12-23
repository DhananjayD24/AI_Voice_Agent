from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, RoomType, TableType
from app.schemas.booking import Cancel, CreateRoom, CreateTable, Lookup, Modify, Reservation
from .availability_service import meal_period, occupancy, room_option, stay_period, table_option
from .context import IST, ToolError, confirmation, identity, now, reviewed_total
from .hotel_service import estimate, hotel, owned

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


async def preview(db: AsyncSession, request: Request) -> tuple[str, Decimal]:
    """Read a provisional quote. Creation rechecks availability under lock."""
    if isinstance(request, CreateRoom):
        row = await db.get(RoomType, request.room_type_id)
    else:
        row = await db.get(TableType, request.table_type_id)
    if row is None:
        raise ToolError("INVENTORY_NOT_FOUND", "Unknown inventory category.")
    return row.name, (await quote(db, request, row)).amount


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
    if (expected := reviewed_total()) is not None and expected != price.amount:
        raise ToolError("PRICE_CHANGED", "The price changed. Please request a new quote.")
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


async def lookup(db: AsyncSession, request: Lookup) -> dict:
    query = select(Booking).where(Booking.customer_phone == identity(request.customer_phone))
    if request.booking_type:
        query = query.where(Booking.booking_type == request.booking_type)
    if request.status:
        query = query.where(Booking.status == request.status)
    rows = await db.scalars(query.order_by(Booking.start_time, Booking.booking_reference))
    return {"bookings": [details(row) for row in rows]}


async def cancel(db: AsyncSession, request: Cancel) -> dict:
    """Apply the live policy under a booking lock without issuing payments."""
    row = await owned(db, request.booking_reference, request.customer_phone, lock=True)
    if row.status == "cancelled":
        raise ToolError("BOOKING_ALREADY_CANCELLED", "The booking is already cancelled.")
    if row.status != "confirmed" or row.end_time <= now():
        raise ToolError("CANCELLATION_NOT_ALLOWED", "Completed bookings cannot be cancelled.")
    confirmation(request)
    terms = estimate(await hotel(db), row.booking_type, row)
    if terms.applicable_rule.get("action") == "contact_reception":
        raise ToolError("CONTACT_RECEPTION", "Contact reception for this cancellation.",
                        **terms.model_dump(exclude_none=True))
    row.status = "cancelled"
    await db.flush()
    return {"booking": details(row), **terms.model_dump(exclude_none=True)}


def changes(row: Booking, request: Modify) -> Request:
    """Overlay only supplied changes onto the existing local reservation."""
    values = request.model_dump(exclude_none=True, exclude={"booking_reference", "customer_phone"})
    if not values:
        raise ToolError("INVALID_INPUT", "Specify at least one change.")
    updated = {key.removeprefix("new_"): value for key, value in values.items()}
    start = row.start_time.astimezone(IST)
    original = dict(customer_name=row.customer_name, customer_phone=row.customer_phone,
                    quantity=row.quantity, guest_count=row.guest_count)
    if row.booking_type == "room":
        original.update(room_type_id=row.room_type_id, check_in=start.date(),
                        check_out=row.end_time.astimezone(IST).date())
        schema = CreateRoom
    else:
        original.update(table_type_id=row.table_type_id, reservation_date=start.date(),
                        reservation_time=start.time())
        schema = CreateTable
    if updated.keys() - original.keys():
        raise ToolError("INVALID_INPUT", "The changes are incompatible with the booking type.")
    return schema.model_validate(original | updated)


async def modify(db: AsyncSession, request: Modify) -> dict:
    """Retain the original reservation until locked inventory and price checks pass."""
    row = await owned(db, request.booking_reference, request.customer_phone, lock=True)
    if row.status != "confirmed" or row.end_time <= now():
        raise ToolError("MODIFICATION_NOT_ALLOWED", "Only active confirmed bookings can change.")
    proposed = changes(row, request)
    confirmation(request)
    inventory = await lock_inventory(db, proposed, row.room_type_id or row.table_type_id)
    price = await quote(db, proposed, inventory, exclude=row.id)
    difference = price.amount - row.total_amount
    row.start_time, row.end_time = price.start, price.end
    row.total_amount = price.amount
    row.guest_count, row.quantity = proposed.guest_count, proposed.quantity
    if isinstance(proposed, CreateRoom):
        row.room_type_id = proposed.room_type_id
    else:
        row.table_type_id = proposed.table_type_id
    await db.flush()
    return {"booking": details(row), "price_difference": difference}
