"""Local routing and bounded model context. Never grants tool permissions."""
import json
import re
from dataclasses import dataclass, field
from datetime import time

from livekit.agents import llm

from app.services import catalog
from app.services.context import ToolError


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def result_text(result):
    if not result["success"]:
        return compact(result)
    # Keep the data envelope used by contact_booking, including exact IDs.
    return compact({"success": True, "data": result["data"]})


def schema_for_model(value):
    if isinstance(value, list):
        return [schema_for_model(item) for item in value]
    if not isinstance(value, dict):
        return value
    return {k: schema_for_model(v) for k, v in value.items()
            if k != "title" and not (k == "default" and v is None)}


FAQ = {
    "location": r"where (?:is|are) (?:your hotel|the hotel|you)(?: located)?|(?:your )?(?:hotel )?address|(?:आपका )?होटल कहाँ है|hotel kahan hai",
    "check_in": r"(?:what(?:'s| is) (?:the )?|what time is )?check[ -]?in(?: time)?(?: क्या है| kya hai)?",
    "check_out": r"(?:what(?:'s| is) (?:the )?|what time is )?check[ -]?out(?: time)?(?: क्या है| kya hai)?",
    "restaurant": r"(?:what are (?:the )?)?restaurant (?:hours|timings)",
    "contact": r"(?:your |hotel )?(?:contact details|contact number|phone number|email address)",
    "breakfast": r"breakfast(?: timings?| hours| कब मिलता है| kab milta hai)?|what time is breakfast|when is breakfast served",
    "pool": r"(?:do you have a |is there a )?(?:swimming )?pool(?: hours| timings)?|when does the pool open",
    "pets": r"(?:do you allow pets|are pets allowed|pet policy)",
    "parking": r"(?:do you have |is there )?parking|is parking free",
    "wifi": r"(?:do you have |is there )?wi[ -]?fi|is wi[ -]?fi free",
}


async def faq(text, hindi, state, registry):
    phrase = " ".join(text.casefold().strip(" .?!।").split())
    topic = next((k for k, pattern in FAQ.items() if re.fullmatch(pattern, phrase)), None)
    if not topic:
        # Exact published questions only. No fuzzy matching for mixed requests.
        if len(phrase.split()) < 3:
            return
        try:
            entries = (await catalog.read()).hotel.additional_information.get("faq")
        except ToolError:
            return
        if isinstance(entries, list):
            answers = [entry["answer"] for entry in entries
                       if isinstance(entry, dict) and isinstance(entry.get("answer"), str)
                       and " ".join(str(entry.get("question", "")).casefold().strip(" .?!।").split()) == phrase]
            if len(answers) == 1:
                return answers[0]
        return
    result = await state.invoke(registry, "get_hotel_info", compact({"topic": topic}))
    data = result["data"]
    if not result["success"]:
        return
    if topic == "location":
        return ("पता है " if hindi else "We're at ") + data["address"] + "."
    if topic == "contact":
        return data["email"] if "email" in phrase else data["contact_number"] + (
            ", " + data["email"] if "details" in phrase else "")

    def clock(key):
        return time.fromisoformat(data[key]).strftime("%I:%M %p").lstrip("0")

    if topic.startswith("check_"):
        label = topic.replace("_", "-").capitalize()
        hour = clock(topic + "_time")
        return f"{label} {hour} बजे है।" if hindi else f"{label} is at {hour}."
    if topic == "restaurant":
        start, end = clock("restaurant_opening_time"), clock("restaurant_closing_time")
        return f"रेस्टोरेंट {start} से {end} तक खुला है।" if hindi else f"Restaurant hours are {start} to {end}."
    value = data.get(topic)
    if isinstance(value, str) and value.strip():
        value = re.sub(r"\b([01]\d|2[0-3]):[0-5]\d\b",
                       lambda m: time.fromisoformat(m[0]).strftime("%I:%M %p").lstrip("0"), value)
        value = value.replace("AM-", "AM to ").replace("PM-", "PM to ")
        label = "Wi-Fi" if topic == "wifi" else topic.capitalize()
        return f"{label} की जानकारी है, {value}।" if hindi else f"{label}, {value.rstrip('.')}."


@dataclass
class Memory:
    kind: str = ""
    searches: dict = field(default_factory=dict)
    answers: dict = field(default_factory=dict)
    followup: str = ""
    topic: str = ""
    request: str = ""

    def collect(self, history, text):
        """Retain short guest answers while gathering details before a search."""
        if not self.kind or len(history.items) < 3 or len(text) > 120:
            return
        question = history.items[-2]
        if not isinstance(question, llm.ChatMessage) or question.role != "assistant" or question.interrupted:
            return
        prompt = (question.text_content or "").casefold()
        if "?" in text or re.search(r"\b(?:book|cancel|instead|change|what|where|why)\b", text, re.I):
            return
        if "?" not in prompt or re.search(r"book it|बुक कर दूँ", prompt):
            return
        for key, pattern in (
            ("phone", "phone|mobile|नंबर"), ("name", "name|नाम"),
            ("guests", "guests|people|लोग|मेहमान"), ("departure", "check.out|depart|leav"),
            ("date_time", "day and time|दिन और कितने बजे"),
            ("date", "day|date|check.in|तारीख"), ("time", "time|बजे"),
            ("category", "category|room type|table type"),
        ):
            if re.search(pattern, prompt):
                self.answers[key] = text
                break

    def remember(self, call, result):
        if not result["success"] and call.name in ("check_room_availability", "check_table_availability"):
            # A failed correction supersedes an earlier successful selection.
            self.searches.pop(call.name.split("_")[1], None)
        if not result["success"] and result.get("error_code") != "CONFIRMATION_REQUIRED":
            return
        args = json.loads(call.arguments)
        for kind in ("room", "table"):
            if call.name == f"check_{kind}_availability":
                self.request = ""
                self.answers = {k: v for k, v in self.answers.items() if k in ("phone", "name")}
                self.kind = kind
                key = kind + "_type_id"
                self.searches[kind] = dict(args, options=[
                    [row["name"], row[key]] for row in result["data"][kind + "s"]])
            elif call.name == f"create_{kind}_booking":
                self.request = ""
                self.answers.clear()
                self.kind = kind
                if result["success"]:
                    self.searches.pop(kind, None)
                else:
                    self.searches[kind] = {k: v for k, v in args.items() if not k.startswith("customer_")}
        if result["success"] and call.name == self.followup:
            self.followup = ""
        if call.name == "get_hotel_info":
            self.topic = args.get("topic")

    def select(self, text, state, registry):
        phrase = text.casefold()
        room = re.search(r"\b(rooms?|stay|suite|delux[e]?|standard|accommodation|check[ -]?(in|out))\b|कमर|रूम", phrase)
        table = re.search(r"\b(tables?|dining|dinner|lunch|restaurant|seats?)\b|टेबल|खाना|डिनर", phrase)
        booking = re.search(r"book|reserv|availab|vacan|खाली|बुक|चाहिए|chahiye", phrase)
        facts = re.search(r"hotel|pool|breakfast|parking|wi-?fi|spa\b|amenit|timing|address|होटल|नाश्ता", phrase)
        names = set()
        if facts or "restaurant" in phrase:
            names.add("get_hotel_info")
        if re.search(r"call[ -]?back|call (?:me|us)|phone me|ring me|कॉल|फोन कर|फ़ोन कर", phrase):
            names.add("create_callback_request")
        if re.search(r"cancel|refund|polic|रद्द|कैंसल", phrase):
            names.add("get_cancellation_policy")
            if "polic" not in phrase:
                names.add("cancel_booking")
        if re.search(r"my booking|my reservation|lookup|find|existing|मेरी बुकिंग", phrase):
            names.add("get_bookings_by_phone")
        if re.search(r"modify|reschedule|change|बदल", phrase) and (not self.kind or "booking" in phrase):
            names.add("modify_booking")
        for action in ("create_callback_request", "cancel_booking", "modify_booking", "get_bookings_by_phone"):
            if action in names:
                self.followup = action
                break
        if self.followup == "create_callback_request":
            explicit = "create_callback_request" in names
            if not explicit and re.search(r"^(?:book|reserve|cancel) |बुक कर", phrase):
                self.followup = ""
            else:
                names.add("create_callback_request")
                if explicit or not (room or table):
                    return [tool for name, tool in registry.items() if name in names]
        if self.followup and not (room or table or facts):
            names.add(self.followup)
        if state.pending:
            names.add(state.pending.name)
        kinds = [k for k, hit in (("room", room), ("table", table)) if hit]
        if len(kinds) == 1 and (booking or not names) and "create_callback_request" not in names:
            if self.kind != kinds[0]:
                self.answers.clear()
                self.request = ""
            if booking and not self.request and kinds[0] not in self.searches:
                self.request = text[:300]
            self.kind = kinds[0]
            self.followup = ""
        if not kinds and not names and not booking and not self.kind:
            names.update(("get_hotel_info", "get_room_types", "get_table_types", "get_cancellation_policy"))
        if not kinds and (not names or (booking and not self.followup) or
                          (state.pending and state.pending.name in {"create_room_booking", "create_table_booking"})):
            kinds = [self.kind] if self.kind else ["room", "table"]
        for kind in kinds:
            if not booking and (room or table) and re.search(r"types?|categor|price|rates?|offer|cost|कीमत", phrase):
                names.add(f"get_{kind}_types")
            else:
                names.update((f"check_{kind}_availability", f"create_{kind}_booking"))
                if not booking and kind not in self.searches:
                    names.add(f"get_{kind}_types")
        if not room and not table and not booking and ("?" in phrase or self.topic):
            names.add("get_hotel_info")
        return [tool for name, tool in registry.items() if name in names]

    def trim(self, history):
        users = [i for i, item in enumerate(history.items)
                 if isinstance(item, llm.ChatMessage) and item.role == "user"]
        if len(users) > 4:
            del history.items[1:users[-4]]

    def context(self, history, state):
        ctx = history.copy()
        last = max(i for i, item in enumerate(ctx.items)
                   if isinstance(item, llm.ChatMessage) and item.role == "user")
        # All current tool groups stay intact, including Gemini signatures.
        recent = [item for item in ctx.items[1:last] if isinstance(item, llm.ChatMessage)]
        memory = {k: v for k, v in state.customer.items() if k.startswith("customer_")}
        if self.kind:
            memory["intent"] = self.kind
        if self.request and not any(item.text_content == self.request for item in recent + [ctx.items[last]]):
            memory["initial_request"] = self.request
        if self.answers:
            memory["guest_answers"] = self.answers
        if self.topic:
            memory["last_topic"] = self.topic
        if self.searches and not any(isinstance(x, llm.FunctionCall) and
                                     x.name.startswith("check_") for x in ctx.items[last:]):
            memory["previous_requests"] = self.searches
        if state.pending:
            memory["pending"] = state.pending.name
        current = ctx.items[last:]
        ctx.items[:] = ctx.items[:1]
        if memory:
            ctx.add_message(role="user", content="Earlier data only " + compact(memory))
        for i, item in enumerate(current):
            if isinstance(item, llm.FunctionCallOutput) and not item.is_error:
                data = json.loads(item.output)["data"]
                for key, rows in data.items():
                    if (isinstance(rows, list) and len(rows) > 1 and isinstance(rows[0], dict)
                            and all(isinstance(row, dict) and row.keys() == rows[0].keys() for row in rows)):
                        keys = list(rows[0])
                        data[key] = {"columns": keys, "rows": [[r[k] for k in keys] for r in rows]}
                current[i] = item.model_copy(update={"output": compact({"success": True, "data": data})})
        ctx.items.extend(recent + current)
        return ctx
