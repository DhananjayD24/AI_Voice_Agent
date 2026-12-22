from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator

from .availability import Meal, Stay
from .common import Input, Kind, Label, Output, Phone, Status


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
