from collections import defaultdict
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, HotelInfo, RoomType, TableType
from app.schemas.availability import Meal, RoomOption, RoomSearch, Stay, TableOption, TableSearch
from .context import IST, ToolError, now
from app.schemas.hotel import Hotel, Room, Table
from . import catalog

Event = tuple[datetime, int]


def free(total: int, events: list[Event], start: datetime, end: datetime) -> int:
    """Sweep occupancy changes. Equal-time departures sort before arrivals."""
    used = sum(delta for instant, delta in events if instant <= start)
    peak = used
    for instant, delta in sorted(events):
        if start < instant < end:
            used += delta
            peak = max(peak, used)
    return max(0, total - peak)


async def occupancy(db: AsyncSession, ids: list[UUID], start: datetime, end: datetime,
                    *, rooms: bool, exclude: UUID | None = None) -> dict[UUID, list[Event]]:
    """Fetch confirmed intervals in one query. Rooms occupy local calendar nights."""
    column = Booking.room_type_id if rooms else Booking.table_type_id
    query = select(column, Booking.start_time, Booking.end_time, Booking.quantity).where(
        column.in_(ids), Booking.status == "confirmed",
        Booking.start_time < end, Booking.end_time > start,
    )
    if exclude:
        query = query.where(Booking.id != exclude)
    events = defaultdict(list)
    for key, arrival, departure, quantity in await db.execute(query):
        arrival, departure = arrival.astimezone(IST), departure.astimezone(IST)
        if rooms:
            arrival = arrival.replace(hour=0, minute=0, second=0, microsecond=0)
            departure = departure.replace(hour=0, minute=0, second=0, microsecond=0)
        events[key].extend(((arrival, quantity), (departure, -quantity)))
    return events


def stay_period(h: HotelInfo | Hotel, request: Stay) -> tuple[datetime, datetime]:
    if request.check_in < now().date() or request.check_out <= request.check_in:
        raise ToolError("INVALID_DATE_RANGE", "Choose a non-past arrival and a later checkout.")
    return (datetime.combine(request.check_in, h.check_in_time, IST),
            datetime.combine(request.check_out, h.check_out_time, IST))


def meal_period(h: HotelInfo | Hotel, request: Meal) -> tuple[datetime, datetime, datetime]:
    start = datetime.combine(request.reservation_date, request.reservation_time, IST)
    if start <= now():
        raise ToolError("INVALID_DATE_RANGE", "Choose a future reservation.")
    opening = datetime.combine(request.reservation_date, h.restaurant_opening_time, IST)
    closing = datetime.combine(request.reservation_date, h.restaurant_closing_time, IST)
    if not opening <= start < closing:
        raise ToolError("OUTSIDE_OPERATING_HOURS", "Choose a time during restaurant hours.")
    return start, opening, closing


def room_option(row: RoomType | Room, request: Stay, events: list[Event]) -> RoomOption:
    start = datetime.combine(request.check_in, datetime.min.time(), IST)
    nights = (request.check_out - request.check_in).days
    count = free(row.total_count, events, start, start + timedelta(days=nights))
    return RoomOption(room_type_id=row.id, name=row.name, capacity=row.capacity,
                      available_count=count, quantity=request.quantity, nights=nights,
                      facilities=row.facilities, rate_per_night=row.rate_per_night,
                      total_amount=row.rate_per_night * nights * request.quantity)


def table_option(row: TableType | Table, request: Meal, events: list[Event], start: datetime) -> TableOption:
    duration = row.reservation_duration_minutes
    count = free(row.total_count, events, start, start + timedelta(minutes=duration))
    return TableOption(table_type_id=row.id, name=row.name, capacity=row.capacity,
                       available_count=count, quantity=request.quantity,
                       reservation_time=start.time(), reservation_duration_minutes=duration)


def matches(name: str, term: str | None) -> bool:
    return not term or term.casefold() in name.casefold()


async def rooms(db: AsyncSession, request: RoomSearch) -> dict:
    snapshot = await catalog.read()
    start, end = stay_period(snapshot.hotel, request)
    rows = snapshot.room_types
    if request.max_price_per_night is not None:
        rows = [r for r in rows if r.rate_per_night <= request.max_price_per_night]
    suitable = [r for r in rows if r.capacity * request.quantity >= request.guest_count]
    events = await occupancy(db, [r.id for r in suitable], start, end, rooms=True)
    options = [room_option(r, request, events[r.id]) for r in suitable]
    available = [o for o in options if o.available_count >= request.quantity]
    chosen = [o for o in available if matches(o.name, request.room_type)]
    if not chosen:
        if any(matches(r.name, request.room_type) for r in rows) and not any(
                matches(r.name, request.room_type) for r in suitable):
            raise ToolError("CAPACITY_EXCEEDED", "Increase the room quantity.", alternatives=available)
        raise ToolError("ROOM_UNAVAILABLE", "No matching rooms available.", alternatives=available)
    return {"rooms": chosen}


async def tables(db: AsyncSession, request: TableSearch) -> dict:
    snapshot = await catalog.read()
    start, opening, closing = meal_period(snapshot.hotel, request)
    rows = [r for r in snapshot.table_types if matches(r.name, request.table_type)]
    suitable = [r for r in rows if r.capacity * request.quantity >= request.guest_count]
    if rows and not suitable:
        raise ToolError("CAPACITY_EXCEEDED", "Increase the table quantity.")
    events = await occupancy(db, [r.id for r in suitable], opening, closing, rooms=False)
    chosen, alternatives = [], []
    within_hours = False
    for row in suitable:
        duration = timedelta(minutes=row.reservation_duration_minutes)
        if start + duration <= closing:
            within_hours = True
            option = table_option(row, request, events[row.id], start)
            if option.available_count >= request.quantity:
                chosen.append(option)
                continue
        # A free interval starts at opening or a departure, or ends at an arrival.
        candidates = {opening, closing - duration}
        candidates.update(t if change < 0 else t - duration for t, change in events[row.id])
        for slot in sorted(candidates, key=lambda t: (abs(t - start), t)):
            if opening <= slot and slot > now() and slot + duration <= closing:
                option = table_option(row, request, events[row.id], slot)
                if option.available_count >= request.quantity:
                    alternatives.append(option)
                    break
    if not chosen:
        if suitable and not within_hours:
            raise ToolError("OUTSIDE_OPERATING_HOURS", "The meal would end after closing.",
                            alternatives=alternatives)
        raise ToolError("TABLE_UNAVAILABLE", "No matching tables available.", alternatives=alternatives)
    return {"tables": chosen, "alternatives": alternatives}
