import pytest

from .demo import demo_call
from scripts.chat import terminal


@pytest.mark.asyncio
async def test_terminal_script(monkeypatch, capsys):
    # Advance simulated time between provider selections, past the demo 429.
    from itertools import count
    monkeypatch.setattr("app.agent.providers.monotonic", count(step=3).__next__)
    commands = iter(["hello", "city?", "/status", "repeat", "/status", "next", "/status",
                     "/confirm", "/new", "hello", "/quit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(commands))
    await terminal(demo_call)
    output = capsys.readouterr().out
    assert output.count("AI receptionist for Sahyadri Valley Resort") == 2
    assert output.count("Model: demo-gemini") == 2
    assert output.count("Model: demo-groq") == 1
    assert "Approval unavailable" in output
