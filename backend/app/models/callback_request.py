from sqlalchemy import Enum, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record


class CallbackRequest(Record):
    __tablename__ = "callback_requests"

    customer_name: Mapped[str]
    customer_phone: Mapped[str]
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Enum("pending", "completed", name="callback_status"))
