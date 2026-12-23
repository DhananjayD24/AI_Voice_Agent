from contextlib import nullcontext
from functools import wraps
from inspect import signature
from typing import Any, Awaitable, Callable

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.common import Input, Response
from app.services.context import ToolError

Result = dict[str, Any]
Service = Callable[[AsyncSession, Any], Awaitable[Result]]
Tool = Callable[..., Awaitable[Result]]


def tool(schema: type[Input], service: Service, message: str, *,
         database: bool | Callable[[Input], bool] = True) -> Callable[[Tool], Tool]:
    """Validate the public signature, then open a transaction only for live operations."""
    def decorate(fn: Tool) -> Tool:
        parameters = signature(fn)

        @wraps(fn)
        async def invoke(*args: Any, **kwargs: Any) -> Result:
            try:
                request = schema.model_validate(parameters.bind(*args, **kwargs).arguments)
            except (TypeError, ValidationError):
                return Response(success=False, error_code="INVALID_INPUT",
                                message="Check the supplied parameters.", data={}).model_dump()
            try:
                needs_db = database(request) if callable(database) else database
                if needs_db:
                    from app.db.session import Session
                    transaction = Session.begin()
                else:
                    transaction = nullcontext(None)

                async with transaction as session:
                    data = await service(session, request)
                    result = Response(success=True, message=message, data=data)
                    return result.model_dump(mode="json", exclude_none=True)
            except ToolError as error:
                result = Response(success=False, message=error.message,
                                  error_code=error.code, data=error.data)
            except Exception:
                result = Response(success=False, error_code="DATABASE_ERROR", data={},
                                  message="The operation could not be completed.")
            return result.model_dump(mode="json")
        invoke.input_schema = schema
        return invoke
    return decorate
