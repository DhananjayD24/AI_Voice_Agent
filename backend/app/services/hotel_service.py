from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, HotelInfo
from app.schemas.hotel import Hotel, Policy, PolicyDetails, Rooms, Tables, Topic
from . import catalog
from .context import ToolError, identity, now


async def hotel(db: AsyncSession) -> HotelInfo:
    row = await db.get(HotelInfo, 1)
    if row is None:
        raise ToolError("HOTEL_NOT_FOUND", "Hotel information is unavailable.")
    return row


async def info(db: AsyncSession | None, request: Topic) -> dict:
    """Search only stored fields and FAQ entries, never generate missing answers."""
    data = (await catalog.read()).hotel.model_dump()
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


async def rooms(db: AsyncSession | None, request: Rooms) -> dict:
    rows = (await catalog.read()).room_types
    if request.guest_count:
        rows = [r for r in rows if r.capacity >= request.guest_count]
    if request.max_price_per_night is not None:
        rows = [r for r in rows if r.rate_per_night <= request.max_price_per_night]
    if request.room_type:
        name = request.room_type.casefold()
        rows = [r for r in rows if name in r.name.casefold()]
    return {"room_types": rows}


async def tables(db: AsyncSession | None, request: Tables) -> dict:
    rows = (await catalog.read()).table_types
    return {"table_types": [t for t in rows if t.capacity >= (request.guest_count or 1)]}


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


def estimate(h: HotelInfo | Hotel, kind: str, booking: Booking | None = None) -> PolicyDetails:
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


async def policy(db: AsyncSession | None, request: Policy) -> dict:
    if not request.booking_reference:
        snapshot = await catalog.read()
        return estimate(snapshot.hotel, request.booking_type).model_dump(exclude_none=True)
    # A personal refund must use current rules and verified ownership.
    assert db is not None
    booking = await owned(db, request.booking_reference, kind=request.booking_type)
    return estimate(await hotel(db), request.booking_type, booking).model_dump(exclude_none=True)
