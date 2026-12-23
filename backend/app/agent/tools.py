"""LiveKit tool declarations and the call's trusted application boundary."""
import inspect
import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from time import perf_counter
from uuid import UUID, uuid4

from livekit.agents import function_tool, llm
from pydantic import ValidationError

from .budget import schema_for_model
from app import tools
from app.schemas.common import Input, normalize_phone
from app.services.context import ExecutionContext, trusted
from app.tools.runner import Result

log = logging.getLogger("arya.tools")


@dataclass(frozen=True, repr=False)
class Pending:
    name: str
    request: Input
    request_id: UUID = field(default_factory=uuid4)


@dataclass(repr=False)
class CallTools:
    """Only the application can verify identity or approve the exact pending request."""
    customer: dict = field(default_factory=dict)
    tool_count: int = 0
    results: list[tuple[str, Result]] = field(default_factory=list)
    pending: Pending | None = None
    verified_phone: str | None = None
    approved: Pending | None = None
    total: Decimal | None = None

    def verify(self, verified_phone: str) -> None:
        """Host only. Call after an external identity check."""
        phone = normalize_phone(verified_phone)
        if self.verified_phone and phone != self.verified_phone:
            raise ValueError("Start a new call to change identity")
        self.verified_phone = phone

    def approve(self, request_id: UUID) -> None:
        """Host only. Bind a reviewed confirmation to one immutable request ID."""
        if not self.pending or self.pending.request_id != request_id:
            raise ValueError("No matching pending request")
        self.approved = self.pending

    def decline(self) -> None:
        self.pending = self.approved = None
        self.total = None

    def clear(self) -> None:
        self.customer.clear()
        self.results.clear()
        self.tool_count = 0
        self.verified_phone = None
        self.decline()

    def _register(self, name: str) -> llm.RawFunctionTool:
        operation = getattr(tools, name)
        schema: type[Input] = operation.input_schema
        declaration = {
            "name": name,
            "description": inspect.getdoc(operation) or name,
            "parameters": schema_for_model(schema.model_json_schema()),
        }

        @function_tool(raw_schema=declaration)
        async def execute(raw_arguments: dict) -> Result:
            request = schema.model_validate(raw_arguments)
            approved = self.approved
            context = ExecutionContext(
                verified_phone=self.verified_phone,
                total=self.total if approved else None,
                approved=approved.request if approved else None,
                request_id=approved.request_id if approved else None,
            )
            with trusted(context):
                result = await operation(**raw_arguments)
            for key in ("customer_name", "customer_phone", "guest_count", "quantity"):
                if key in request.model_fields_set:
                    self.customer[key] = getattr(request, key)
            if result.get("error_code") == "CONFIRMATION_REQUIRED":
                if not self.pending or self.pending.request != request:
                    self.pending = Pending(name, request)
                    self.approved = None
            elif approved and approved.request == request and result["success"]:
                # Keep the same retry key until the next user turn.
                self.pending = None
            return result

        return execute

    def registry(self) -> dict[str, llm.RawFunctionTool]:
        return {name: self._register(name) for name in tools.__all__}

    async def invoke(self, registry: dict, name: str, arguments: str) -> Result:
        """Dispatch only allowlisted names. Never log arguments, outputs or exception bodies."""
        start = perf_counter()
        known = name in registry
        try:
            if not known:
                raise ValueError
            args = json.loads(arguments)
            if not isinstance(args, dict):
                raise ValueError
            result = await registry[name](args)
        except (ValidationError, ValueError, TypeError):
            result = {"success": False, "message": "Check the tool and its arguments.",
                      "error_code": "INVALID_INPUT", "data": {}}
        except Exception:
            result = {"success": False, "message": "The tool is unavailable.",
                      "error_code": "TOOL_ERROR", "data": {}}
        label = name if known else "unknown"
        self.tool_count += 1
        self.results.append((label, result))
        del self.results[:-16]  # retain at least one full round for verification checks
        log.info("tool=%s status=%s elapsed_ms=%.1f", label, result.get("error_code", "ok"),
                 (perf_counter() - start) * 1000)
        return result
