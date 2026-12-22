"""Explicit integration check for a freshly seeded demo database."""
import asyncio
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.db.session import Session, engine
from scripts.seed import (
    IST, Booking, CallbackRequest, HotelInfo, RoomType, TableType, check_inventory, fixtures,
)


async def verify():
    async with Session() as session:
        assert await session.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
        rows = {}
        for model in (HotelInfo, RoomType, TableType, Booking, CallbackRequest):
            rows[model] = (await session.scalars(select(model))).all()
            print(model.__tablename__, len(rows[model]))
        anchor = next(b for b in rows[Booking] if b.booking_reference == "ROOM-0001")
        today = anchor.start_time.astimezone(IST).date() + timedelta(days=5)
        for model, expected in fixtures(today).items():
            actual = {r.id: r for r in rows[model]}
            assert len(actual) == len(expected)
            for entry in expected:
                record = actual[entry["id"]]
                for key, value in entry.items():
                    assert getattr(record, key) == value, (model.__tablename__, key)
        limits = {r.id: r.total_count for m in (RoomType, TableType) for r in rows[m]}
        check_inventory(rows[Booking], limits)

        # Each failing statement is isolated. The outer session never commits.
        cases = [
            (HotelInfo, dict(id=2), "23514"),
            (RoomType, dict(capacity=0), "23514"),
            (RoomType, dict(rate_per_night=-1), "23514"),
            (RoomType, dict(total_count=-1), "23514"),
            (TableType, dict(capacity=0), "23514"),
            (TableType, dict(total_count=-1), "23514"),
            (TableType, dict(reservation_duration_minutes=0), "23514"),
            (Booking, dict(guest_count=0), "23514"),
            (Booking, dict(quantity=0), "23514"),
            (Booking, dict(total_amount=-1), "23514"),
            (Booking, dict(end_time=Booking.start_time), "23514"),
            (Booking, dict(room_type_id=None, table_type_id=None), "23514"),
            (Booking, dict(room_type_id=uuid4(), table_type_id=None, booking_type="room"), "23503"),
            (Booking, dict(table_type_id=uuid4(), room_type_id=None, booking_type="table"), "23503"),
            (Booking, dict(booking_reference="ROOM-0001"), "23505"),
            (RoomType, dict(name="Standard Room"), "23505"),
            (TableType, dict(name="Two-seater"), "23505"),
        ]
        for model, values, code in cases:
            try:
                async with session.begin_nested():
                    await session.execute(update(model).values(**values).execution_options(
                        synchronize_session=False
                    ))
            except IntegrityError as exc:
                assert exc.orig.sqlstate == code
            else:
                raise AssertionError((model.__tablename__, list(values)))
        print("Verified fixture values, inventory and", len(cases), "constraint failures")


async def main():
    try:
        await verify()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        raise SystemExit(f"Verification failed ({type(exc).__name__})") from None
