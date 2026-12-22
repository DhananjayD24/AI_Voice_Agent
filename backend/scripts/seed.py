import asyncio
import json
from collections import defaultdict
from datetime import datetime, time, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.models import Booking, CallbackRequest, HotelInfo, RoomType, TableType

IST = ZoneInfo("Asia/Kolkata")
DATA = Path(__file__).resolve().parents[1] / "data" / "seed_data.json"
NAMES = ("Asha Kale", "Neil Roy", "Riya Dev", "Kabir Rao", "Mira Shah",
         "Tara Pai", "Arun Das", "Isha Nair", "Vivek Sen", "Uma Patil")


def stable_id(key):
    return uuid5(NAMESPACE_URL, f"https://sahyadri.example/demo/{key}")


def customer(i):
    index = i % len(NAMES)
    return dict(customer_name=NAMES[index], customer_phone=f"+91000000{index:04d}")


def fixtures(today):
    data = json.loads(DATA.read_text(encoding="utf-8"))
    hotel = data["hotel"]
    for key in ("check_in_time", "check_out_time", "restaurant_opening_time", "restaurant_closing_time"):
        hotel[key] = time.fromisoformat(hotel[key])

    bookings = []
    for kind, count in (("room", 20), ("table", 15)):
        categories = data[kind + "_types"]
        for category in categories:
            category["id"] = stable_id(category["name"])
        for i in range(count):
            category = categories[i % 4]
            # Separate visits to each category by four days, except for cancellations.
            offset = i - 5 if i != 5 or kind == "table" else -1
            status = "completed" if i < 4 else "confirmed"
            if i in (4, 11):
                status = "cancelled"
            if i == 11:
                offset = 2  # Same slot as the fully reserved category at index 7.
            day = today + timedelta(days=offset)
            quantity = category["total_count"] if i == 7 else (2 if i == 8 else 1)
            if kind == "room":
                nights = 1 if i < 4 else 1 + i % 3
                start = datetime.combine(day, hotel["check_in_time"], IST)
                end = datetime.combine(day + timedelta(days=nights), hotel["check_out_time"], IST)
                amount = category["rate_per_night"] * quantity * nights
            else:
                start = datetime.combine(day, time((9, 13, 18, 20)[i % 4]), IST)
                end = start + timedelta(minutes=category["reservation_duration_minutes"])
                amount = 0
            reference = f"{kind.upper()}-{i + 1:04d}"
            bookings.append(dict(
                id=stable_id(reference), booking_reference=reference, **customer(i),
                booking_type=kind, room_type_id=category["id"] if kind == "room" else None,
                table_type_id=category["id"] if kind == "table" else None,
                guest_count=quantity * (category["capacity"] - (i // 4) % 2),
                quantity=quantity, start_time=start, end_time=end, total_amount=amount,
                status=status,
            ))

    reasons = ("Wedding banquet quote", "Lost camera in lobby", "Corporate rate contract",
               "Invoice tax correction", "Film shoot permission")
    callbacks = [
        dict(id=stable_id(reason), **customer(i), reason=reason,
             status="completed" if i == 0 else "pending")
        for i, reason in enumerate(reasons)
    ]
    return {HotelInfo: [hotel], RoomType: data["room_types"], TableType: data["table_types"],
            Booking: bookings, CallbackRequest: callbacks}


def check_inventory(rows, limits):
    events = defaultdict(list)
    for row in rows:
        if row.status != "cancelled":
            key = row.room_type_id or row.table_type_id
            events[key].extend([(row.start_time, row.quantity), (row.end_time, -row.quantity)])
    peaks = {}
    for key, changes in events.items():
        used = peaks[key] = 0
        for _, delta in sorted(changes):  # Departures first at equal timestamps.
            used += delta
            peaks[key] = max(peaks[key], used)
            if used > limits[key]:
                raise ValueError("Inventory exceeded")
    return peaks


async def seed():
    from app.db.session import Session, engine

    counts = {}
    try:
        async with Session.begin() as session:
            await session.execute(text(
                "LOCK TABLE room_types, table_types, bookings IN SHARE ROW EXCLUSIVE MODE"
            ))
            data = fixtures(datetime.now(IST).date())
            for model, rows in data.items():
                stmt = insert(model).values(rows).on_conflict_do_nothing().returning(model.id)
                counts[model.__tablename__] = len((await session.scalars(stmt)).all())
            if counts["bookings"]:
                limits = {}
                for model in (RoomType, TableType):
                    limits.update((await session.execute(select(model.id, model.total_count))).all())
                check_inventory(await session.scalars(select(Booking)), limits)
    finally:
        await engine.dispose()
    print("Inserted", counts, "Total:", sum(counts.values()))


if __name__ == "__main__":
    try:
        asyncio.run(seed())
    except Exception as exc:
        raise SystemExit(
            f"Seed failed ({type(exc).__name__}). Check DATABASE_URL, migrations and inventory."
        ) from None
