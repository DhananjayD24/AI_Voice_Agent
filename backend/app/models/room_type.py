from decimal import Decimal

from sqlalchemy import CheckConstraint, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record


class RoomType(Record):
    __tablename__ = "room_types"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="capacity"),
        CheckConstraint("total_count >= 0", name="stock"),
        CheckConstraint("rate_per_night >= 0 AND rate_per_night <> 'NaN'", name="rate"),
    )

    name: Mapped[str] = mapped_column(unique=True)
    capacity: Mapped[int]
    total_count: Mapped[int]
    description: Mapped[str] = mapped_column(Text)
    facilities: Mapped[list] = mapped_column(JSONB)
    rate_per_night: Mapped[Decimal] = mapped_column(Numeric(12, 2))
