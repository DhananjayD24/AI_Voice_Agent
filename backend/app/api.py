"""Public property details, private staff views and short-lived call grants."""
import secrets
from collections import deque
from datetime import timedelta
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from livekit import api
from sqlalchemy import func, or_, select

from app.core.config import settings
from app.db.session import Session
from app.models import Booking, CallbackRequest, RoomType, TableType
from app.schemas.common import Kind, Status
from app.schemas.hotel import Rooms, Tables, Topic
from app.services import hotel_service


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api", dependencies=[Depends(no_store)])
issued: deque[float] = deque()


def staff(authorization: str = Header(default="")) -> None:
    key = settings.dashboard_key.get_secret_value()
    if not key or not secrets.compare_digest(authorization.encode(), f"Bearer {key}".encode()):
        raise HTTPException(401, "Staff access required.")


@router.get("/hotel")
async def overview():
    async with Session() as db:
        return {
            "hotel": await hotel_service.info(db, Topic()),
            **await hotel_service.rooms(db, Rooms()),
            **await hotel_service.tables(db, Tables()),
        }


async def page_of(query, page: int, size: int) -> dict:
    async with Session() as db:
        count = await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
        result = await db.execute(query.limit(size).offset((page - 1) * size))
        return {"total": count, "items": [dict(row) for row in result.mappings()]}


@router.get("/bookings", dependencies=[Depends(staff)])
async def bookings(q: str = Query("", max_length=100), kind: Kind | None = None,
                   status: Status | None = None, page: int = Query(1, ge=1),
                   size: int = Query(10, ge=1, le=50)):
    query = select(
        Booking.booking_reference, Booking.booking_type, Booking.customer_name,
        Booking.customer_phone, Booking.guest_count, Booking.quantity,
        Booking.start_time, Booking.end_time, Booking.total_amount, Booking.status,
        func.coalesce(RoomType.name, TableType.name).label("category"),
    ).outerjoin(RoomType, Booking.room_type_id == RoomType.id).outerjoin(
        TableType, Booking.table_type_id == TableType.id)
    if kind:
        query = query.where(Booking.booking_type == kind)
    if status:
        query = query.where(Booking.status == status)
    if q.strip():
        query = query.where(or_(*(column.icontains(q.strip(), autoescape=True) for column in (
            Booking.booking_reference, Booking.customer_name, Booking.customer_phone,
            RoomType.name, TableType.name))))
    return await page_of(query.order_by(Booking.updated_at.desc(), Booking.id), page, size)


@router.get("/callbacks", dependencies=[Depends(staff)])
async def callbacks(q: str = Query("", max_length=100),
                    status: Literal["pending", "completed"] | None = None,
                    page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=50)):
    cb = CallbackRequest
    query = select(cb.id, cb.customer_name, cb.customer_phone, cb.reason, cb.created_at, cb.status)
    if status:
        query = query.where(cb.status == status)
    if q.strip():
        query = query.where(or_(*(c.icontains(q.strip(), autoescape=True)
                                 for c in (cb.customer_name, cb.customer_phone, cb.reason))))
    return await page_of(query.order_by(cb.created_at.desc(), cb.id), page, size)


@router.post("/token")
async def token(x_arya_call: str = Header(default="")):
    # No CORS allowance. A browser must use the same-origin dashboard.
    if x_arya_call != "start":
        raise HTTPException(403, "Start the call from the dashboard.")
    key = settings.livekit_api_key.get_secret_value()
    secret = settings.livekit_api_secret.get_secret_value()
    if not key or not secret or not settings.livekit_url.startswith(("wss://", "ws://")):
        raise HTTPException(503, "LiveKit is not configured.")
    now = monotonic()
    while issued and now - issued[0] >= 60:
        issued.popleft()
    if len(issued) >= 20:
        raise HTTPException(429, "Please wait before starting another call.")
    issued.append(now)
    room, identity = "arya-" + uuid4().hex, "guest-" + uuid4().hex
    grant = api.VideoGrants(room_join=True, room=room, can_publish=True,
                            can_publish_sources=["microphone"], can_subscribe=True,
                            can_publish_data=False)
    dispatch = api.RoomAgentDispatch(agent_name=settings.livekit_agent_name)
    jwt = (api.AccessToken(key, secret).with_identity(identity).with_grants(grant)
           .with_ttl(timedelta(minutes=5))
           .with_room_config(api.RoomConfiguration(agents=[dispatch], max_participants=2))
           .to_jwt())
    return {"url": settings.livekit_url, "token": jwt}
