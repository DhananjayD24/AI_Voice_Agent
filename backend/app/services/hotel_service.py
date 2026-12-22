from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, HotelInfo, RoomType, TableType
from app.schemas.hotel import Hotel, Policy, PolicyDetails, Room, Rooms, Table, Tables, Topic
from .context import ToolError, identity, now


async def hotel(db: AsyncSession) -> HotelInfo:
    row = await db.get(HotelInfo, 1)
    if row is None:
        raise ToolError("HOTEL_NOT_FOUND", "Hotel information is unavailable.")
    return row


async def info(db: AsyncSession, request: Topic) -> dict:
    """Search only stored fields and FAQ entries, never generate missing answers."""
    data = Hotel.model_validate(await hotel(db)).model_dump()
    if not request.topic:
        return data
    key = request.topic.lower().replace("-", "_").replace(" ", "_")
    groups = {
        "location": ("address", "city", "state"), "contact": ("contact_number", "email"),
        "restaurant": ("restaurant_opening_time", "restaurant_closing_time"),
        "timings": ("check_in_time", "check_out_time", "restaurant_opening_time",
                    "restaurant_closing_time"),
        "policies": ("cancellation_policy", "pets", "children"),
    }
    key = {"checkout": "check_out", "checkin": "check_in", "wi_fi": "wifi",
           "faqs": "faq", "swimming_pool": "pool", "pet_policy": "pets",
           "restaurant_hours": "restaurant"}.get(key, key)
    fields = {**data, **data["amenities"], **data["additional_information"]}
    keys = groups.get(key, [name for name in fields if key in name])
    result = {name: fields[name] for name in keys if name in fields}
    if not result:
        matches = [item for item in fields.get("faq", []) if request.topic.lower() in str(item).lower()]
        if matches:
            return {"faq": matches}
        raise ToolError("TOPIC_NOT_FOUND", "No stored information for this topic.")
    return result


async def rooms(db: AsyncSession, request: Rooms) -> dict:
    query = select(RoomType).order_by(RoomType.rate_per_night)
    if request.guest_count:
        query = query.where(RoomType.capacity >= request.guest_count)
    if request.max_price_per_night is not None:
        query = query.where(RoomType.rate_per_night <= request.max_price_per_night)
    if request.room_type:
        query = query.where(RoomType.name.icontains(request.room_type, autoescape=True))
    return {"room_types": [Room.model_validate(r) for r in await db.scalars(query)]}


async def tables(db: AsyncSession, request: Tables) -> dict:
    query = select(TableType).order_by(TableType.capacity)
    if request.guest_count:
        query = query.where(TableType.capacity >= request.guest_count)
    return {"table_types": [Table.model_validate(t) for t in await db.scalars(query)]}


async def owned(db: AsyncSession, reference: str, phone: str | None = None,
                *, lock: bool = False, kind: str | None = None) -> Booking:
    """Filter by verified owner in SQL before returning any booking details."""
    query = select(Booking).where(Booking.booking_reference == reference.upper(),
                                  Booking.customer_phone == identity(phone))
    if kind:
        query = query.where(Booking.booking_type == kind)
    row = await db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise ToolError("BOOKING_NOT_FOUND", "No matching booking was found.")
    return row


def estimate(h: HotelInfo, kind: str, booking: Booking | None = None) -> PolicyDetails:
    rules = h.cancellation_policy.get(kind)
    if rules and booking is None:
        return PolicyDetails(policy=rules)
    if booking and rules:
        hours = Decimal(str((booking.start_time - now()).total_seconds())) / 3600
        for rule in rules:
            if "min_hours_inclusive" in rule and hours < rule["min_hours_inclusive"]:
                continue
            if "max_hours_exclusive" in rule and hours >= rule["max_hours_exclusive"]:
                continue
            amount = None
            if "refund_percent" in rule:
                percent = Decimal(str(rule["refund_percent"]))
                if not 0 <= percent <= 100:
                    break
                amount = (booking.total_amount * percent / 100).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP)
            elif rule.get("action") == "free_cancellation":
                amount = booking.total_amount
            elif rule.get("action") != "contact_reception":
                break
            return PolicyDetails(policy=rules, applicable_rule=rule, estimated_refund=amount)
    raise ToolError("POLICY_UNAVAILABLE", "Contact reception for the applicable policy.")


async def policy(db: AsyncSession, request: Policy) -> dict:
    booking = None
    if request.booking_reference:
        booking = await owned(db, request.booking_reference, kind=request.booking_type)
    return estimate(await hotel(db), request.booking_type, booking).model_dump(exclude_none=True)
