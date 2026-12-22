from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from .booking import Customer
from .common import Output


class Callback(Customer):
    reason: str = Field(min_length=5, max_length=1000)

    @field_validator("reason")
    @classmethod
    def meaningful(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 5 or sum(c.isalpha() for c in value) < 3:
            raise ValueError("Describe the reason for the call")
        return value


class Receipt(Output):
    callback_request_id: UUID
    status: Literal["pending", "completed"]
    duplicate: bool
