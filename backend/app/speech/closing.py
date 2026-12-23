"""Only close on a complete, unambiguous farewell or hang-up request."""
import re

_END = re.compile(
    r"(?:(?:ok(?:ay)?|thanks|thank you|please|बस|जी|धन्यवाद|ठीक है) )*"
    r"(?:good ?bye|good bye arya|thank you so much bye|bye(?: bye)?|that['’]?s all(?: for now)?|that is all|nothing else|"
    r"(?:end|disconnect|cut) (?:the |this |my )?call|hang up|end call now|"
    r"(?:call|कॉल|फोन|फ़ोन) (?:cut|बंद|कट|disconnect|काट) (?:kar do|karo|kijiye|कर दो|करो|कीजिए|दो|दीजिए)|"
    r"bas itna hi|aur kuch nahi|बस इतना ही|और कुछ नहीं|अलविदा|बाय(?: बाय)?|धन्यवाद बस)"
    r"(?: (?:please|thanks|thank you|bye|arya|आर्या|जी|धन्यवाद))*",
    re.I,
)


def farewell(text: str) -> str | None:
    message = " ".join(re.sub(r"[,.!?।]+", " ", text).split())
    if not _END.fullmatch(message):
        return None
    return "धन्यवाद, नमस्ते।" if re.search(r"[\u0900-\u097f]", text) else "Thank you. Goodbye!"
