"""Per-call LiveKit models. No background replay of customer conversations."""
import asyncio
import logging
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic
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


def retry_seconds(response):
    headers = getattr(response, "headers", {}) or {}
    value = headers.get("retry-after") or headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(1, seconds) if math.isfinite(seconds) else None


class _CallStream(FallbackLLMStream):
    """LiveKit 1.9.6 normally probes recovery with a copy of the entire prompt."""

    async def _try_generate(self, *, llm: llm.LLM, check_recovery: bool = False) -> AsyncIterator[llm.ChatChunk]:
        adapter = self._fallback_adapter
        adapter.attempts += 1
        adapter.retry_after.pop(llm, None)
        started = monotonic()
        usage = None
        try:
            async for chunk in super()._try_generate(llm=llm, check_recovery=check_recovery):
                if chunk.usage:
                    usage = chunk.usage  # cumulative snapshot, never sum chunks
                yield chunk
            adapter.failures.pop(llm, None)
            adapter.blocked.pop(llm, None)
        except Exception as exc:
            # LiveKit's default exception logging can include prompts and guest details.
            # Some SDKs wrap status exceptions. Inspect only status and retry delay.
            errors = [exc]
            for _ in range(3):
                inner = errors[-1].__cause__ or errors[-1].__context__
                if not inner or inner in errors:
                    break
                errors.append(inner)
            status = getattr(exc, "status_code", None)
            if any(getattr(e, "status_code", None) == 429 for e in errors):
                status = 429
                strikes = min(adapter.failures.get(llm, 0) + 1, 5)
                adapter.failures[llm] = strikes
                delay = adapter.retry_after.pop(llm, None) or next(
                    (d for e in errors if (d := retry_seconds(getattr(e, "response", None))) is not None),
                    2 ** strikes)
                adapter.blocked[llm] = monotonic() + delay
                log.warning("rate_limit model=%s http_status=429 cooldown_s=%.1f", llm.model, delay)
            log.warning("provider_attempt_failed model=%s reason=%s http_status=%s",
                        llm.model, _failure_reason(exc), status if isinstance(status, int) else "-")
            raise
        finally:
            log.info("provider=%s model=%s latency_ms=%.1f input_tokens=%s output_tokens=%s tools=%d",
                     llm.label, llm.model, (monotonic() - started) * 1000,
                     usage.prompt_tokens if usage else "-", usage.completion_tokens if usage else "-",
                     len(self._tools))

    def _try_recovery(self, llm: llm.LLM) -> None:
        # Allow selection on the next failure. Sticky ordering still favors the
        # last success. Do not issue background requests after a call ends.
        adapter = self._fallback_adapter
        adapter._status[adapter._llm_instances.index(llm)].available = True


class Providers(llm.FallbackAdapter):
    """A sticky adapter owned by one call, with at most one try per model."""

    def __init__(self, models: list[llm.LLM], timeout: float):
        self.blocked = {}
        self.failures = {}
        self.attempts = 0
        self.retry_after = {}
        for model in models:
            if isinstance(model, groq.LLM):
                # Pinned LiveKit discards HTTP headers when translating OpenAI errors.
                # Capture just the delay before the streaming task propagates the 429.
                async def capture(response, target=model):
                    if response.status_code == 429 and (delay := retry_seconds(response)):
                        self.retry_after[target] = delay

                model._client._client.event_hooks["response"].append(capture)
        super().__init__(models, sticky=True, max_retry_per_llm=0,
                         attempt_timeout=timeout, first_token_timeout=timeout,
                         retry_on_chunk_sent=False)
        self.models = models
        self.timeout = timeout
        self.on("llm_availability_changed", self._availability)

    def _llm_order(self):
        now = monotonic()
        return [i for i in super()._llm_order()
                if self.blocked.get(self._llm_instances[i], 0) <= now]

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
