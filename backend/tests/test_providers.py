import asyncio

import pytest
from livekit.agents import APIConnectionError, APIStatusError, llm

from app.agent.providers import Providers, build_providers
from app.core.config import Settings

pytestmark = pytest.mark.asyncio


class Script(llm.LLM):
    """Script the provider boundary while exercising LiveKit's real streams."""
    def __init__(self, name, *responses):
        super().__init__()
        self.name = name
        self.responses = list(responses)
        self.requests = []
        self.closed = False

    @property
    def model(self):
        return self.name

    def chat(self, *, chat_ctx, tools, conn_options, **kwargs):
        self.requests.append(chat_ctx.copy())
        return ScriptStream(self, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)

    async def aclose(self):
        self.closed = True


class ScriptStream(llm.LLMStream):
    async def _run(self):
        for item in self._llm.responses.pop(0):
            if isinstance(item, Exception):
                raise item
            if isinstance(item, asyncio.Event):
                await item.wait()
                continue
            if isinstance(item, llm.CompletionUsage):
                self._event_ch.send_nowait(llm.ChatChunk(id="example", usage=item))
                continue
            delta = (llm.ChoiceDelta(content=item) if isinstance(item, str)
                     else llm.ChoiceDelta(tool_calls=[item]))
            self._event_ch.send_nowait(llm.ChatChunk(id="example", delta=delta))


async def complete(adapter):
    ctx = llm.ChatContext()
    ctx.add_message(role="user", content="private caller text")
    async with adapter.chat(chat_ctx=ctx) as stream:
        return "".join([chunk.delta.content async for chunk in stream])


@pytest.mark.parametrize("failure", [
    APIStatusError("private caller text", status_code=429),
    APIConnectionError("private caller text"),
    asyncio.Event(),
])
async def test_sticky_and_return(failure, caplog):
    a = Script("groq", [failure], ["back"])
    b = Script("gemini", ["one"], ["two"], [APIConnectionError()])
    adapter = Providers([a, b], .2)
    try:
        assert await complete(adapter) == "one"
        assert await complete(adapter) == "two"
        assert len(a.requests) == 1
        if isinstance(failure, APIStatusError):
            assert adapter.blocked[a] > 0
            adapter.blocked[a] = 0  # simulate quota replenishment
        assert await complete(adapter) == "back"
        assert "private caller text" not in caplog.text
        assert "provider_failed" in caplog.text
        assert "provider_attempt_failed model=groq" in caplog.text
        if isinstance(failure, APIStatusError):
            assert "http_status=429" in caplog.text
        if isinstance(failure, asyncio.Event):
            assert "reason=TimeoutError" in caplog.text
    finally:
        await adapter.aclose()
    assert a.closed and b.closed


async def test_bounded_outage():
    models = [Script(name, [APIConnectionError()]) for name in ("groq", "gemini")]
    adapter = Providers(models, .2)
    with pytest.raises(APIConnectionError):
        await asyncio.wait_for(complete(adapter), 2)
    await adapter.aclose()
    assert [len(m.requests) for m in models] == [1, 1]


async def test_plugins_construct_without_network():
    adapter = build_providers(Settings(groq_api_key="test", gemini_api_key="test"))
    assert len(adapter.models) == 2
    await adapter.aclose()
    assert build_providers(Settings(groq_api_key="", gemini_api_key="")) is None


async def test_streamed_validation_error_is_classified_without_sensitive_data(caplog):
    error = APIConnectionError()
    error.__cause__ = RuntimeError("tool call validation failed: reservation_time for private guest 9876543210")
    adapter = Providers([Script("groq", [error]), Script("gemini", ["ok"])], 1)
    try:
        assert await complete(adapter) == "ok"
        assert "reason=tool_validation_reservation_time" in caplog.text
        assert "private guest" not in caplog.text and "9876543210" not in caplog.text
    finally:
        await adapter.aclose()
