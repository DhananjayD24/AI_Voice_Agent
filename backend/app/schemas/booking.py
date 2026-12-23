from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, field_validator

from .availability import LocalTime, Meal, Stay
from .common import Count, Input, Kind, Label, Output, Phone, Status


def validate_name(value: str) -> str:
    if not any(c.isalpha() for c in value) or not value.isprintable():
        raise ValueError("Enter a customer name")
    return value


class Customer(Input):
    customer_name: Annotated[Label, AfterValidator(validate_name)]
    customer_phone: Phone


class CreateRoom(Customer, Stay):
    room_type_id: UUID


class CreateTable(Customer, Meal):
    table_type_id: UUID


class Reservation(Output):
    booking_reference: str
    booking_type: Kind
    room_type_id: UUID | None
    table_type_id: UUID | None
    guest_count: int
    quantity: int
    start_time: datetime
    end_time: datetime
    total_amount: Decimal
    status: Status


class Lookup(Input):
    customer_phone: Phone
    booking_type: Kind | None = None
    status: Status | None = None


class Cancel(Input):
    booking_reference: Label
    customer_phone: Phone


class Modify(Cancel):
    new_check_in: date | None = None
    new_check_out: date | None = None
    new_reservation_date: date | None = None
    new_reservation_time: LocalTime | None = None
    new_guest_count: Count | None = None
    new_quantity: Count | None = None
    new_room_type_id: UUID | None = None
    new_table_type_id: UUID | None = None

    @field_validator("new_reservation_time")
    @classmethod
    def local_time(cls, value: time | None) -> time | None:
        return Meal.local_time(value) if value is not None else None
