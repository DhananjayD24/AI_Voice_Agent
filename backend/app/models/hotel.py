from datetime import time

from sqlalchemy import CheckConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps


class HotelInfo(Timestamps, Base):
    __tablename__ = "hotel_info"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=1)
    name: Mapped[str]
    description: Mapped[str] = mapped_column(Text)
    address: Mapped[str] = mapped_column(Text)
    city: Mapped[str]
    state: Mapped[str]
    contact_number: Mapped[str]
    email: Mapped[str]
    check_in_time: Mapped[time]
    check_out_time: Mapped[time]
    restaurant_opening_time: Mapped[time]
    restaurant_closing_time: Mapped[time]
    amenities: Mapped[dict] = mapped_column(JSONB)
    cancellation_policy: Mapped[dict] = mapped_column(JSONB)
    additional_information: Mapped[dict] = mapped_column(JSONB)
