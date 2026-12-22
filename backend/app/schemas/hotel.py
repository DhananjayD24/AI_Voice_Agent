from datetime import time
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field

from .common import Count, Input, Kind, Label, Output

Budget = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class Topic(Input):
    topic: Label | None = None


class Tables(Input):
    guest_count: Count | None = None


class Rooms(Tables):
    max_price_per_night: Budget | None = None
    room_type: Label | None = None


class Policy(Input):
    booking_type: Kind
    booking_reference: Label | None = None


class Hotel(Output):
    name: str
    description: str
    address: str
    city: str
    state: str
    contact_number: str
    email: str
    check_in_time: time
    check_out_time: time
    restaurant_opening_time: time
    restaurant_closing_time: time
    amenities: dict
    additional_information: dict
    cancellation_policy: dict


class Category(Output):
    id: UUID
    name: str
    capacity: int
    total_count: int


class Room(Category):
    facilities: list[str]
    description: str
    rate_per_night: Decimal


class Table(Category):
    reservation_duration_minutes: int


class PolicyDetails(Output):
    policy: list[dict[str, Any]]
    applicable_rule: dict | None = None
    estimated_refund: Decimal | None = None
