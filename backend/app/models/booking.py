from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Index, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record


class Booking(Record):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint(
            "(booking_type = 'room' AND room_type_id IS NOT NULL AND table_type_id IS NULL) OR "
            "(booking_type = 'table' AND table_type_id IS NOT NULL AND room_type_id IS NULL)",
            name="matching_inventory",
        ),
        CheckConstraint("end_time > start_time", name="interval"),
        CheckConstraint("guest_count > 0", name="guests"),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("total_amount >= 0 AND total_amount <> 'NaN'", name="amount"),
        Index("ix_room_dates", "room_type_id", "start_time", "end_time"),
        Index("ix_table_times", "table_type_id", "start_time", "end_time"),
    )

    booking_reference: Mapped[str] = mapped_column(unique=True)
    customer_name: Mapped[str]
    customer_phone: Mapped[str] = mapped_column(index=True)
    booking_type: Mapped[str] = mapped_column(Enum("room", "table", name="booking_type"))
    room_type_id: Mapped[UUID | None] = mapped_column(ForeignKey("room_types.id"))
    table_type_id: Mapped[UUID | None] = mapped_column(ForeignKey("table_types.id"))
    guest_count: Mapped[int]
    quantity: Mapped[int] = mapped_column(server_default="1")
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(
        Enum("confirmed", "cancelled", "completed", name="booking_status")
    )
