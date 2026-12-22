import inspect
import json

import pytest

from app import tools


@pytest.mark.asyncio
async def test_public_contract():
    assert len(set(tools.__all__)) == 12
    private = {"verified", "confirmed", "consent", "context", "request_id", "total_amount"}
    for name in tools.__all__:
        function = getattr(tools, name)
        assert inspect.iscoroutinefunction(function)
        assert function.__doc__
        parameters = inspect.signature(function).parameters
        assert not private.intersection(parameters)
        assert all(p.annotation is not inspect.Parameter.empty for p in parameters.values())
        result = await function(verified=True)
        assert result["success"] is False and result["error_code"] == "INVALID_INPUT"
        json.dumps(result)
