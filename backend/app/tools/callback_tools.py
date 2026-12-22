from app.schemas.callback import Callback
from app.services import callback_service
from .runner import Result, tool


@tool(Callback, callback_service.create, "Callback request recorded.")
async def create_callback_request(customer_name: str, customer_phone: str, reason: str) -> Result:
    """Request a human callback with consent, an Indian mobile and a specific enquiry."""
    ...
