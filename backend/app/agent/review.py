"""Voice consent applies to one fully played reservation or callback summary."""
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4

from livekit.agents import llm

from app.schemas.booking import CreateRoom, CreateTable
from app.schemas.callback import Callback
from app.services.booking_service import preview
from app.services.context import ToolError

from .tools import Pending


@dataclass(frozen=True)
class Review:
    request_id: UUID
    amount: Decimal | None
    message: str
    hindi: bool


def decision(text: str) -> str | None:
    phrase = " ".join(re.sub(r"[,.!?।]+", " ", text.casefold()).split())
    if re.fullmatch(r"(?:(?:haan|han|हाँ|हां)(?: ji| जी)? |जी |yes )?"
                    r"(?:(?:बुक|book|confirm|कन्फर्म|कंफर्म|कन्फ़र्म|कंफ़र्म) )?"
                    r"(?:कर ?दो|करो|कर दीजिए|कर दीजिये|कर दें|kar do|kardo|kar dijiye)"
                    r"(?: जी| please)?|(?:yes )?(?:please )?(?:go ahead and )?"
                    r"(?:book (?:it|the room|the table)|confirm (?:it|the booking|my booking)|go ahead) please|"
                    r"(?:yes )?(?:please )?go ahead and (?:book|confirm) it", phrase):
        return "approve"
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
    if isinstance(request, Callback):
        phone = " ".join(request.customer_phone[-10:])
        if hindi:
            message = (f"{request.customer_name}, {request.reason} के लिए {phone} पर "
                       "कॉलबैक का अनुरोध भेज दूँ?")
        else:
            message = (f"{request.customer_name}, shall I request a callback at {phone} "
                       f"about {request.reason}?")
        return Review(pending.request_id, None, message, hindi)
    if not isinstance(request, (CreateRoom, CreateTable)):
        raise ToolError("INVALID_INPUT", "Only new reservations and callbacks can be approved by voice.")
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


def contact_booking(history: llm.ChatContext) -> llm.FunctionToolCall | None:
    """Prepare only from a contiguous availability result and two clear contact answers."""
    if len(history.items) < 6:
        return None
    search, result, first, one, second, two = history.items[-6:]
    if not isinstance(search, llm.FunctionCall) or not isinstance(result, llm.FunctionCallOutput):
        return None
    kind = {"check_room_availability": "room", "check_table_availability": "table"}.get(search.name)
    if not kind or result.call_id != search.call_id or result.is_error:
        return None
    contact = {}
    for question, answer in ((first, one), (second, two)):
        if (not isinstance(question, llm.ChatMessage) or question.role != "assistant" or question.interrupted
                or not isinstance(answer, llm.ChatMessage) or answer.role != "user"):
            return None
        prompt = (question.text_content or "").casefold()
        value = (answer.text_content or "").strip(" .,।")
        if re.search(r"phone|mobile|contact number|नंबर|नम्बर|फ़ोन|फोन", prompt):
            if not re.fullmatch(r"[+\d ()-]+", value):
                return None
            contact["customer_phone"] = "".join(str(int(c)) if c.isdecimal() else c for c in value)
        elif re.search(r"\bname\b|नाम|naam", prompt):
            value = re.sub(r"^(?:my name is|i am|मेरा नाम) ", "", value, flags=re.I).removesuffix(" है")
            if not re.fullmatch(r"[A-Za-zअ-ौ़्]+(?:[ '-][A-Za-zअ-ौ़्]+){0,3}", value):
                return None
            contact["customer_name"] = value
    if len(contact) != 2:
        return None
    rows = json.loads(result.output)["data"][kind + "s"]
    if len(rows) != 1:
        return None
    args = json.loads(search.arguments)
    args.pop(kind + "_type", None)
    args.pop("max_price_per_night", None)
    key = kind + "_type_id"
    args[key] = rows[0][key]
    schema = CreateRoom if kind == "room" else CreateTable
    try:
        request = schema.model_validate({**args, **contact})
    except ValueError:
        return None
    return llm.FunctionToolCall(name=f"create_{kind}_booking", arguments=request.model_dump_json(),
                                call_id=uuid4().hex)
