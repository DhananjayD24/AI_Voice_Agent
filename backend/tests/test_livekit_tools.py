import json
import logging
import re
from uuid import uuid4

import pytest
from livekit.agents import llm
from livekit.agents.llm._provider_format import google, openai

from app import tools
from app.agent.tools import CallTools

pytestmark = pytest.mark.asyncio


async def test_livekit_schemas():
    registry = CallTools().registry()
    assert list(registry) == tools.__all__
    ctx = llm.ToolContext(list(registry.values()))
    assert len(google.to_fnc_ctx(ctx)) == len(openai.to_fnc_ctx(ctx)) == 12
    for name, wrapper in registry.items():
        assert wrapper.info.name == name
        fields = wrapper.info.raw_schema["parameters"]["properties"]
        assert not set(fields).intersection({"context", "verified", "approved", "request_id"})
    result = await registry["get_hotel_info"]({"topic": "name"})
    assert result["data"]["name"] == "Sahyadri Valley Resort"


async def test_trusted_dispatch_and_retry(caplog):
    caplog.set_level(logging.INFO, logger="arya.tools")
    state = CallTools()
    registry = state.registry()
    name = "create_callback_request"
    args = dict(customer_name="Demo Guest", customer_phone="9876543210", reason="Event pricing")
    payload = json.dumps(args)
    for invalid in ["[1]", "bad json", json.dumps(dict(args, verified=True))]:
        assert (await state.invoke(registry, name, invalid))["error_code"] == "INVALID_INPUT"
    assert (await state.invoke(registry, name, payload))["error_code"] == "CONFIRMATION_REQUIRED"
    with pytest.raises(ValueError):
        state.approve(uuid4())
    state.approve(state.pending.request_id)
    first = await state.invoke(registry, name, payload)
    retry = await state.invoke(registry, name, payload)
    assert first["success"] and retry["data"]["duplicate"]
    assert retry["data"]["callback_request_id"] == first["data"]["callback_request_id"]
    assert state.customer["customer_phone"] == "+919876543210"
    assert state.pending is None
    assert (await state.invoke(registry, name, json.dumps(dict(args, reason="Lost bag"))))[
        "error_code"] == "CONFIRMATION_REQUIRED"
    assert state.approved is None
    assert "elapsed_ms" in caplog.text
    assert not any(value in caplog.text for value in args.values())


async def test_identity_does_not_transfer():
    a, b = CallTools(), CallTools()
    name, payload = "get_bookings_by_phone", '{"customer_phone":"9876543210"}'
    a.verify("9876543210")
    assert (await a.invoke(a.registry(), name, payload))["success"]
    assert (await b.invoke(b.registry(), name, payload))["error_code"] == "VERIFICATION_REQUIRED"
    assert not (await b.invoke(b.registry(), "approve", "{}"))["success"]
    a.clear()
    assert not a.customer and not a.results and a.verified_phone is None


async def test_local_table_times_in_tool_declarations_and_runtime():
    registry = CallTools().registry()
    for name in ("check_table_availability", "create_table_booking", "modify_booking"):
        fields = registry[name].info.raw_schema["parameters"]["properties"]
        if name == "modify_booking":
            field = fields["new_reservation_time"]["anyOf"][0]
        else:
            field = fields["reservation_time"]
        assert field["type"] == "string" and "format" not in field
        for value in ("13:00", "21:30:00"):
            assert re.fullmatch(field["pattern"], value)
        for value in ("25:00", "13:60", "13:00:00Z", "13:00:00+05:30"):
            assert not re.fullmatch(field["pattern"], value)
    state = CallTools()
    invalid = json.dumps({"reservation_time": "13:00:00Z", "reservation_date": "2030-01-01",
                          "guest_count": 2})
    assert (await state.invoke(registry, "check_table_availability", invalid))["error_code"] == "INVALID_INPUT"
