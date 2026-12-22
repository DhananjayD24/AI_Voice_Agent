from datetime import date, time
from decimal import Decimal
from uuid import UUID

from pydantic import field_validator

from .common import Count, Input, Label, Output
from .hotel import Budget


class Party(Input):
    guest_count: Count
    quantity: Count = 1


class Stay(Party):
    check_in: date
    check_out: date


class Meal(Party):
    reservation_date: date
    reservation_time: time

    @field_validator("reservation_time")
    @classmethod
    def local_time(cls, value: time) -> time:
        if value.tzinfo is not None:
            raise ValueError("Use local hotel time")
        return value


class RoomSearch(Stay):
    room_type: Label | None = None
    max_price_per_night: Budget | None = None


class TableSearch(Meal):
    table_type: Label | None = None


class Option(Output):
    name: str
    capacity: int
    available_count: int
    quantity: int


class RoomOption(Option):
    room_type_id: UUID
    rate_per_night: Decimal
    nights: int
    total_amount: Decimal
    facilities: list[str]


class TableOption(Option):
    table_type_id: UUID
    reservation_time: time
    reservation_duration_minutes: int
