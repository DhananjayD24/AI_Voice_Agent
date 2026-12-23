"""Opt-in offline request size benchmark. Requires tiktoken and isolated Compose fixtures."""
import json

import pytest
import tiktoken
from livekit.agents import llm
from livekit.agents.llm._provider_format import openai

from app.agent.providers import Providers
from app.agent.session import Call
from .test_conversation import tool, turn
from .test_providers import Script


@pytest.mark.asyncio
async def test_budget(day):
    encoding = tiktoken.get_encoding("o200k_base")
    sizes = []

    class Meter(Script):
        def chat(self, *, chat_ctx, tools, **kwargs):
            payload = dict(messages=openai.to_chat_ctx(chat_ctx)[0],
                           tools=openai.to_fnc_ctx(llm.ToolContext(tools)))
            sizes.append(len(encoding.encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))))
            return super().chat(chat_ctx=chat_ctx, tools=tools, **kwargs)

    model = Meter("offline")
    async with Call(Providers([model], 3)) as call:
        for text, action in [
            ("Where is your hotel?", tool("get_hotel_info", topic="location")),
            ("What time is check-in?", tool("get_hotel_info", topic="checkin")),
            ("Do you have a pool?", tool("get_hotel_info", topic="pool")),
            ("What rooms do you offer?", tool("get_room_types")),
            ("Reserve a table tomorrow at 7 PM for two", tool("check_table_availability",
                reservation_date=str(day), reservation_time="19:00", guest_count=2)),
        ]:
            model.responses = [[action], ["Here are the details."]]
            before = len(sizes)
            await turn(call, text)
            assert call.state.results[-1][1]["success"]
            print(text, sizes[before:])
        for text in ["A window table", "For two", "Same time", "Demo Guest", "9876543210"]:
            model.responses = [["Can you clarify?"]]
            await turn(call, text)
        print("sizes", sizes, "calls", len(sizes), "sum", sum(sizes), "mean", round(sum(sizes)/len(sizes)))
