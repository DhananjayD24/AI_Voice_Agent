from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record


class TableType(Record):
    __tablename__ = "table_types"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="capacity"),
        CheckConstraint("total_count >= 0", name="stock"),
        CheckConstraint("reservation_duration_minutes > 0", name="duration"),
    )

    name: Mapped[str] = mapped_column(unique=True)
    capacity: Mapped[int]
    total_count: Mapped[int]
    reservation_duration_minutes: Mapped[int]
