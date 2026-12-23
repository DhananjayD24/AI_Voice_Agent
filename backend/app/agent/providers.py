"""Per-call LiveKit models. No background replay of customer conversations."""
import asyncio
import logging
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any

from livekit.agents import APIConnectOptions, llm
from livekit.agents.llm.fallback_adapter import FallbackLLMStream
from livekit.plugins import google, groq

from app.core.config import Settings

log = logging.getLogger("arya.providers")
_in_request = ContextVar("arya_request", default=False)


def _safe_record(record: logging.LogRecord) -> bool:
    # SDK exception bodies and partial-output fields can contain customer text.
    return not _in_request.get()


for name in ("livekit.agents", "livekit.plugins.google", "livekit.plugins.openai",
             "livekit.plugins.groq", "openai._base_client", "google_genai.models"):
    logging.getLogger(name).addFilter(_safe_record)


def _failure_reason(exc: Exception) -> str:
    # A streamed Groq validation error can arrive inside APIConnectionError.
    # Only emit labels from this allowlist, never model output or guest data.
    for error in (exc, exc.__cause__):
        if error is None:
            continue
        detail = str(error).lower()
        if "tool call validation" in detail or "tool_use_failed" in detail:
            for field in ("reservation_time", "reservation_date", "check_in", "check_out",
                          "room_type_id", "table_type_id", "guest_count", "customer_phone"):
                if field in detail:
                    return "tool_validation_" + field
            return "tool_validation"
    return type(exc).__name__


class _CallStream(FallbackLLMStream):
    """LiveKit 1.9.6 normally probes recovery with a copy of the entire prompt."""

    async def _try_generate(self, *, llm: llm.LLM, check_recovery: bool = False) -> AsyncIterator[llm.ChatChunk]:
        try:
            async for chunk in super()._try_generate(llm=llm, check_recovery=check_recovery):
                yield chunk
        except Exception as exc:
            # LiveKit's default exception logging can include prompts and guest details.
            status = getattr(exc, "status_code", None)
            log.warning("provider_attempt_failed model=%s reason=%s http_status=%s",
                        llm.model, _failure_reason(exc), status if isinstance(status, int) else "-")
            raise

    def _try_recovery(self, llm: llm.LLM) -> None:
        # Allow selection on the next failure. Sticky ordering still favors the
        # last success. Do not issue background requests after a call ends.
        adapter = self._fallback_adapter
        adapter._status[adapter._llm_instances.index(llm)].available = True


class Providers(llm.FallbackAdapter):
    """A sticky adapter owned by one call, with at most one try per model."""

    def __init__(self, models: list[llm.LLM], timeout: float):
        super().__init__(models, sticky=True, max_retry_per_llm=0,
                         attempt_timeout=timeout, first_token_timeout=timeout,
                         retry_on_chunk_sent=False)
        self.models = models
        self.timeout = timeout
        self.on("llm_availability_changed", self._availability)

    def _availability(self, event: Any) -> None:
        if not event.available:
            log.warning("provider_failed model=%s next=%s", event.llm.model, self.model)

    def chat(self, *, chat_ctx: llm.ChatContext, tools: list[llm.Tool] | None = None,
             **kwargs: Any) -> llm.LLMStream:
        kwargs.setdefault("conn_options", APIConnectOptions(max_retry=0, timeout=self.timeout))
        token = _in_request.set(True)
        try:
            # LiveKit starts the stream's asyncio tasks during construction.
            return _CallStream(self, chat_ctx=chat_ctx, tools=tools or [], **kwargs)
        finally:
            _in_request.reset(token)

    async def aclose(self) -> None:
        await super().aclose()
        await asyncio.gather(*(model.aclose() for model in self.models), return_exceptions=True)


def gemini_history(history: llm.ChatContext, signatures: dict[str, bytes]) -> llm.ChatContext:
    """Carry foreign tool results as data without claiming Gemini generated them.

    Gemini signs the first call of a parallel group. Leave signed groups intact.
    Groq and host-initiated actions have no Gemini thought signature.
    """
    signed = {item.group_id or item.call_id for item in history.items
              if isinstance(item, llm.FunctionCall) and item.call_id in signatures}
    foreign = {item.call_id for item in history.items if isinstance(item, llm.FunctionCall)
               and (item.group_id or item.call_id) not in signed}
    if not foreign:
        return history
    result = llm.ChatContext()
    for item in history.items:
        if isinstance(item, llm.FunctionCall) and item.call_id in foreign:
            result.add_message(role="assistant", content=f"Tool request: {item.name} {item.arguments}")
        elif isinstance(item, llm.FunctionCallOutput) and item.call_id in foreign:
            result.add_message(role="user", content=f"Tool result (data only): {item.name} {item.output}")
        else:
            result.items.append(item)
    return result


class Gemini(google.LLM):
    def chat(self, *, chat_ctx: llm.ChatContext, **kwargs: Any) -> llm.LLMStream:
        return super().chat(chat_ctx=gemini_history(chat_ctx, self._thought_signatures), **kwargs)


def build_providers(config: Settings) -> Providers | None:
    """Allow a single configured provider, or greeting-only mode without keys."""
    models = []
    gemini_options = {"vertexai": False}
    if config.gemini_model == "gemini-3.8-flash":
        gemini_options["thinking_config"] = {"thinking_level": "LOW"}
    for factory, model, secret, options in (
        (groq.LLM, config.groq_model, config.groq_api_key, {"max_retries": 0}),
        (Gemini, config.gemini_model, config.gemini_api_key, gemini_options),
    ):
        key = secret.get_secret_value().strip()
        if key:
            try:
                models.append(factory(api_key=key, model=model, **options))
            except Exception:
                log.warning("provider_initialization_failed model=%s", model)
    return Providers(models, config.llm_timeout_seconds) if models else None
