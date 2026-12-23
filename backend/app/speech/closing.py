"""Only close on a complete, unambiguous farewell or hang-up request."""
import re

_END = re.compile(
    r"(?:(?:ok(?:ay)?|thanks|thank you|please|बस|जी|धन्यवाद|ठीक है) )*"
    r"(?:good ?bye+|thank you so much bye+|have a (?:nice|great|good) day|bye+(?: bye+)?|बाय(?: बाय)?|बाइ|बाई(?: बाई)?|that['’]?s all(?: for now)?|that is all|nothing else|"
    r"(?:end|disconnect|cut) (?:the |this |my )?call|hang up|end call now|"
    r"(?:call|कॉल|फोन|फ़ोन) (?:cut|बंद|कट|disconnect|काट) (?:kar do|karo|kijiye|कर दो|करो|कीजिए|दो|दीजिए)|"
    r"bas itna hi|aur kuch nahi|बस इतना ही|और कुछ नहीं|अलविदा|कॉल खत्म करो|धन्यवाद बस)"
    r"(?: (?:please|thanks|thank you|bye+|have a (?:nice|good|great) day|take care|arya|आर्या|जी|धन्यवाद))*",
    re.I,
)


def farewell(text: str) -> str | None:
    message = " ".join(re.sub(r"[,.!?।]+", " ", text).split())
    if not _END.fullmatch(message):
        return None
    return "धन्यवाद, नमस्ते।" if re.search(r"[\u0900-\u097f]", text) else "Thank you. Goodbye!"


# An LLM may respond to an indirect farewell with its own sign-off. Match
# a terminal sign-off, never a quoted instruction to say goodbye.
_SIGN_OFF = re.compile(
    r"(?:^|[.!।,\n]\s*)(?:(?:thanks|thank you|धन्यवाद)[, !।]+)?"
    r"(?:good ?bye+|bye+(?: bye+)?|बाय(?: बाय)?|बाई|अलविदा|"
    r"have a (?:nice|great|good|wonderful) day|आपका दिन शुभ हो)"
    r"(?:[, !.।]+(?:take care|thanks|thank you|धन्यवाद|have a (?:nice|great|good|wonderful) day|"
    r"आपका दिन शुभ हो|बाय|goodbye|bye+))*[.!।\s]*$", re.I,
)


def signed_off(reply: str) -> bool:
    return bool(_SIGN_OFF.search(reply.strip()))
