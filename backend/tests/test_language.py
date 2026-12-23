import pytest

from app.agent.providers import Providers
from app.agent.session import Call
from .test_conversation import turn
from .test_providers import Script

pytestmark = pytest.mark.asyncio


async def test_language_tracks_guest_across_contact_details():
    model = Script("groq", ["जी"], ["जी"], ["Sure"], ["Yes"])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Hotel")
        for text in ("मुझे कमरा चाहिए", "9876543210", "Can we speak English?", "What is check-in time?"):
            await turn(call, text)
        assert ["only in English" in req.messages()[0].text_content for req in model.requests] == [
            False, False, True, True]


async def test_compare_without_dates():
    async with Call(None) as call:
        call.open_voice("Hotel")
        answer = await turn(call, "What is the diff between standard and delux rooms?")
        assert "Standard" in answer and "Deluxe" in answer and "per night" in answer
        assert "?" not in answer and not call.state.pending
        assert "प्रति रात" in await turn(call, "Standard aur Deluxe mein kya fark hai?")
        assert "sleeps" in await turn(call, "Compare Deluxe and Standard")


async def test_voice_corrects_wrong_language_questions_before_playback():
    model = Script("groq", ["कितने मेह", "मान होंगे?"], ["आपका नाम क्या है?"],
                   ["What is your phone number?"], ["How many guests?"])
    async with Call(Providers([model], 2)) as call:
        call.open_voice("Hotel")
        assert await turn(call, "Can I book a room?") == "How many guests?"
        assert await turn(call, "2") == "What's your name?"
        assert await turn(call, "हिंदी में बात करें") == "आपका मोबाइल नंबर क्या है?"
        assert await turn(call, "9876543210") == "कितने लोग आएँगे?"
        assert call.history.messages()[-1].text_content == "कितने लोग आएँगे?"
