import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

Kind = Literal["room", "table"]
Status = Literal["confirmed", "cancelled", "completed"]
Count = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


def normalize_phone(value: str) -> str:
    """Canonicalize Indian mobile numbers before any ownership comparison."""
    digits = re.sub(r"[ ()-]", "", value)
    match = re.fullmatch(r"(?:\+?91)?([6-9][0-9]{9})", digits)
    if not match:
        raise ValueError("Invalid mobile number")
    return "+91" + match[1]


Phone = Annotated[str, AfterValidator(normalize_phone),
                  Field(description="Indian mobile number as a string of digits, optionally prefixed with +91.")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Response(BaseModel):
    success: bool
    message: str
    data: dict[str, Any]
    error_code: str | None = None
