"""Voice consent applies to one fully played new reservation summary."""
import re
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.schemas.booking import CreateRoom, CreateTable
from app.services.booking_service import preview
from app.services.context import ToolError

from .tools import Pending


@dataclass(frozen=True)
class Review:
    request_id: UUID
    amount: Decimal
    message: str
    hindi: bool


def decision(text: str) -> str | None:
    phrase = " ".join(re.sub(r"[,.!?।]+", " ", text.casefold()).split())
    if re.fullmatch(r"(?:(?:yes )?(?:please )?(?:confirm(?: it| the booking)?|book it|go ahead)|yes|yes please|"
                    r"haan|han|haan ji|हाँ|हां|हाँ जी|हां जी|जी हाँ|जी हां|कर दीजिए|"
                    r"(?:haan |हाँ |हां |yes )?(?:book|confirm|बुक|कन्फर्म) (?:kar do|karo|kar dijiye|कर दो|कर दीजिए|कर दो जी))", phrase):
        return "approve"
    if phrase in {"no", "no thanks", "no thank you", "don't book", "नहीं", "nahi", "nahin"}:
        return "decline"
    return None


async def review(pending: Pending, hindi: bool) -> Review:
    from app.db.session import Session

    request = pending.request
    if not isinstance(request, (CreateRoom, CreateTable)):
        raise ToolError("INVALID_INPUT", "Only new reservations can be approved by voice.")
    async with Session() as db:
        name, amount = await preview(db, request)
    if isinstance(request, CreateRoom):
        dates = f"{request.check_in:%d %b} {'से' if hindi else 'to'} {request.check_out:%d %b %Y}"
    else:
        dates = f"{request.reservation_date:%d %b %Y}, {request.reservation_time:%I:%M %p}"
    units = f"{request.quantity} " if request.quantity > 1 else ""
    guests = "guest" if request.guest_count == 1 else "guests"
    price = f", ₹{amount:,.2f}" if amount else ""
    if hindi:
        message = f"{request.customer_name}, {units}{name}, {dates}, {request.guest_count} मेहमान{price}। बुक कर दूँ?"
    else:
        message = f"{request.customer_name}, {units}{name}, {dates}, {request.guest_count} {guests}{price}. Shall I book it?"
    return Review(pending.request_id, amount, message, hindi)
