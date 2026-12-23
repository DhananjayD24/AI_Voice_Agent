"""Apply conversational wording before the transcript, history and TTS diverge."""
import re

# Only hold likely follow-up questions and self-references. Ordinary answers
# still stream immediately, even when the provider pauses mid-sentence.
_START = ("what", "which", "when", "how", "could", "would", "please", "can",
          "किस", "कित", "कब", "कौन", "क्या", "कृपया", "आप", "मैं", "मुझे",
          "kit", "kis", "kab", "kaun", "kya", "aap", "main", "mai ", "kripya")
_HINT = re.compile(r"yyyy|dd[-/]mm|hh:mm|24\s*[- ]?(?:hrs?|hours?|घंट|घण्ट)|"
                   r"for example|e\.g\.|उदा\.|उदाहरण|जैसे कि|\bformat\b|फॉर्मेट|प्रारूप", re.I)
_ASK = re.compile(r"[?？]|बताइ|बताएं|बताएँ|please|bataiye|bataye", re.I)
_DATE = re.compile(r"तारी[खख़]|डेट|दिनांक|दिन|\bdate\b|\bday\b|tarikh|tareekh|yyyy", re.I)
_TIME = re.compile(r"समय|टाइम|बजे|वक्त|वक़्त|\btime\b|baje|hh:mm", re.I)
_GUESTS = re.compile(r"कितने (?:मेहमान|लोग)|कितने व्यक्त|मेहमानों की संख्या|"
                     r"how many (?:people|guests|persons)|number of guests|kitne (?:log|guest)", re.I)


def wording(text: str, target: bool | None = None) -> str:
    text = re.sub(r"(देख|कर|बता|सक|ले|दे)ता (हूँ|हूं|हुं|हु)", r"\1ती हूँ", text)
    text = re.sub(r"\b(dekh|kar|sak|le|de)ta (hu+n?|hoon)\b", r"\1ti hoon", text, flags=re.I)
    text = re.sub(r"\b(raha|rahaa) (hu+n?|hoon)\b", "rahi hoon", text, flags=re.I)
    text = text.replace("रहा हूँ", "रही हूँ").replace("रहा हूं", "रही हूँ")
    if not _ASK.search(text) and not re.search(r"yyyy|hh:mm|dd[-/]mm", text, re.I):
        return text
    hindi = bool(re.search("[अ-ह]", text))
    hinglish = bool(re.search(r"\b(?:kitne|kis|kab|aap|baje|chahiye|bataiye)\b", text, re.I))
    if target is not None and target != (hindi or hinglish):
        hindi, hinglish = target, False
        if re.search(r"phone|mobile|contact number|मोबाइल|फ़ोन|फोन|नंबर", text, re.I):
            return "आपका मोबाइल नंबर क्या है?" if target else "What's your phone number?"
        if re.search(r"your (?:full )?name|आपका नाम|अपना नाम|aapka naam", text, re.I):
            return "आपका नाम क्या है?" if target else "What's your name?"
        arrival = re.search(r"check[ -]?in|चेक[ -]?इन", text, re.I)
        departure = re.search(r"check[ -]?out|चेक[ -]?आउट", text, re.I)
        if arrival and departure:
            return "आप कब आएँगे और कब जाएँगे?" if target else "What are your check-in and check-out dates?"
        if arrival:
            return "आप कब आएँगे?" if target else "When will you check in?"
        if departure:
            return "आप कब जाएँगे?" if target else "When will you check out?"
    if _GUESTS.search(text) and not re.search(r"room capacity|समाते|capacity|fit in", text, re.I):
        return "कितने लोग आएँगे?" if hindi else "Kitne log aayenge?" if hinglish else "How many guests?"
    date, time = bool(_DATE.search(text)), bool(_TIME.search(text))
    if date and time and (_HINT.search(text) or re.search(r"किस|कब|what|which|kis |kab", text, re.I)):
        return "किस दिन और कितने बजे?" if hindi else "Kis din aur kitne baje?" if hinglish else "What day and time?"
    if _HINT.search(text):
        if time:
            return "कितने बजे?" if hindi else "Kitne baje?" if hinglish else "What time?"
        if date:
            return "किस तारीख को?" if hindi else "Kis date ko?" if hinglish else "Which date?"
        if re.search(r"for example|जैसे कि|उदाहरण|उदा\.", text, re.I):
            request = re.split(r"\(|for example|जैसे कि|उदाहरण|उदा\.", text, maxsplit=1, flags=re.I)[0]
            if request.strip():
                return request.strip().rstrip(".।, ") + "?"
    return text


class Reply:
    def __init__(self, target: bool | None = None):
        self.target = target
        self.buffer = ""
        self.streaming = False
        self.asked = False

    def feed(self, part: str) -> str:
        question = re.search(r"[?？]", part)
        if question:
            self.asked = True
            part = part[:question.end()]
        if self.streaming:
            return part
        self.buffer += part
        prefix = self.buffer.lstrip().casefold()
        if self.asked or len(self.buffer) >= 180:
            self.streaming = True
            return self.finish()
        if any(prefix.startswith(word) or word.startswith(prefix) for word in _START):
            return ""
        self.streaming = True
        return self.finish()

    def finish(self) -> str:
        text, self.buffer = self.buffer, ""
        cleaned = wording(text, self.target)
        if cleaned.endswith("?"):
            self.asked = True
        return cleaned
