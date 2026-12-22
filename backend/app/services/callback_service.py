from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CallbackRequest
from app.schemas.callback import Callback, Receipt
from .context import ToolError, confirmation


async def create(db: AsyncSession, request: Callback) -> dict:
    """Serialize callbacks per phone, including before the first request exists."""
    key = confirmation(request)
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:phone, 0))"),
        {"phone": request.customer_phone},
    )
    existing = await db.get(CallbackRequest, key)
    if existing and (existing.customer_phone != request.customer_phone
                     or existing.reason != request.reason
                     or existing.customer_name != request.customer_name):
        raise ToolError("REQUEST_CONFLICT", "Use a new confirmation for changed details.")
    if existing is None:
        pending = select(CallbackRequest).where(
            CallbackRequest.customer_phone == request.customer_phone,
            CallbackRequest.status == "pending",
        )
        existing = next((row for row in await db.scalars(pending)
                         if " ".join(row.reason.split()).casefold() == request.reason.casefold()), None)
    if existing:
        return Receipt(callback_request_id=existing.id, status=existing.status,
                       duplicate=True).model_dump()
    row = CallbackRequest(id=key, status="pending", **request.model_dump())
    db.add(row)
    await db.flush()
    return Receipt(callback_request_id=row.id, status=row.status, duplicate=False).model_dump()
