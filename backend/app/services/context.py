from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Iterator
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from app.schemas.common import Input, normalize_phone

IST = ZoneInfo("Asia/Kolkata")


def now() -> datetime:
    return datetime.now(IST)


class ToolError(Exception):
    def __init__(self, code: str, message: str, **data: object):
        self.code, self.message, self.data = code, message, data
        super().__init__(message)


@dataclass(frozen=True)
class ExecutionContext:
    """Application-only identity and approval for one exact validated request.

    After explicit consent, bind the approved schema and a fresh request UUID.
    Reuse that UUID only for retries of the same customer action.
    """
    verified_phone: str | None = None
    approved: Input | None = None
    request_id: UUID | None = None
    total: Decimal | None = None


_current = ContextVar("receptionist", default=ExecutionContext())


@contextmanager
def trusted(context: ExecutionContext) -> Iterator[None]:
    """Install trusted state for one task and restore it even on failure."""
    token = _current.set(context)
    try:
        yield
    finally:
        _current.reset(token)


def identity(phone: str | None = None) -> str:
    try:
        verified = normalize_phone(_current.get().verified_phone or "")
        if phone is None or verified == phone:
            return verified
    except ValueError:
        pass
    raise ToolError("VERIFICATION_REQUIRED", "Verify the customer's mobile number first.")


def reviewed_total() -> Decimal | None:
    return _current.get().total


def confirmation(request: BaseModel) -> UUID:
    context = _current.get()
    if context.approved != request or not isinstance(context.request_id, UUID):
        raise ToolError("CONFIRMATION_REQUIRED", "Confirm these exact details first.")
    return context.request_id
