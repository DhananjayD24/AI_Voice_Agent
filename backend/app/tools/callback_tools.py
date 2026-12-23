from app.schemas.callback import Callback
from app.services import callback_service
from .runner import Result, tool


@tool(Callback, callback_service.create, "Callback request recorded.")
async def create_callback_request(customer_name: str, customer_phone: str, reason: str) -> Result:
    """Prepare a human callback once name, Indian mobile and specific reason are known.
    Call before confirmation. The app reviews details and obtains consent before saving."""
    ...
