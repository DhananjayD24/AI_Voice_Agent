"""Choose the reply language from guest speech, never from tool output."""
import re


def caller_hindi(text: str, previous: bool) -> bool:
    phrase = text.casefold().strip(" .?!।")
    for language, hindi in (("english|अंग्रेजी|अंग्रेज़ी|इंग्लिश", False),
                            ("hindi|हिंदी|हिन्दी|hinglish", True)):
        if re.search(rf"(?:(?:speak|use|in|switch to|prefer) (?:{language})\b|"
                     rf"(?:{language}) (?:mein|me|m|में|please)|^(?:{language})$)", phrase):
            return hindi
    if re.fullmatch(r"(?:yes|no|ok|okay|confirm|हाँ|हां|जी|हाँ जी|हां जी)(?: please)?", phrase):
        return previous
    if re.search(r"[अ-ह]|\b(kya|kaise|kitna|kitne|kitni|mujhe|chahiye|batao|bataiye|"
                 r"mein|hai|hain|karo|karna|kar do|farak|antar|aap|sakta|sakti)\b", phrase):
        return True
    if re.search(r"\b(what|whats|where|how|when|can|could|would|is|are|do|does|i|my|"
                 r"tell|compare|difference|book|reserve|want|need|please|thanks|hello|hi)\b", phrase):
        return False
    return previous


def comparing(text: str) -> bool:
    return bool(re.search(r"\b(diff(?:erence[s]?)?|compare|vs|versus|farak|fark|antar)\b|फर्क|फ़र्क|अंतर", text, re.I)
                and not re.search(r"availab|vacan|उपलब्ध|खाली", text, re.I))


def comparison(text: str, rooms: list[dict], hindi: bool) -> str | None:
    normalized = re.sub("डीलक्स|डिलक्स|delux\\b", "deluxe",
                       re.sub("स्टैंडर्ड|स्टैण्डर्ड", "standard", text.casefold()))
    words = set(re.findall(r"[a-z]+", normalized))
    selected = [r for r in rooms if words.intersection(r["name"].casefold().split()) - {"room", "suite"}]
    if len(selected) != 2:
        return None
    lines = []
    for room, other in (selected, selected[::-1]):
        extras = [f for f in room["facilities"] if f not in other["facilities"]]
        feature = ", " + ", ".join(extras[:2]) if extras else ""
        name, size = room["name"], room["capacity"]
        price = f"₹{float(room['rate_per_night']):,.2f}".removesuffix(".00")
        lines.append(f"{name} में {size} मेहमान{feature}, {price} प्रति रात।" if hindi else
                     f"{name} sleeps {size}{feature}, at {price} per night.")
    return " ".join(lines)
