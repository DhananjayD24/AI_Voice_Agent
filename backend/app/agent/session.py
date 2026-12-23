"""Transport-independent, cancellable text turns. One Call per connection."""
import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from time import perf_counter
from uuid import UUID, uuid4

from livekit.agents import llm

from app.core.config import settings
from .budget import Memory, faq, result_text
from .language import caller_hindi, comparing, comparison
from .prompt import instructions
from .providers import Providers, build_providers
from app.services.context import ToolError
from .reply import Reply
from .review import Review, contact_booking, decision, review
from .tools import CallTools

log = logging.getLogger("arya.call")
HELLO = re.compile(r"^(?:hello+|hi+|hey|namaste|नमस्ते|हेलो|हैलो)(?=$|[\s,.!?।:;-])[\s,.!?।:;-]*", re.I)
UNAVAILABLE = "I couldn't finish that request. Please try again."
MAX_ROUNDS = 5
MAX_CALLS = 8


class Call:
    """Own one history, provider selection, tool state and idle timer."""

    def __init__(self, providers: Providers | None, idle_seconds: float | None = None):
        self.providers = providers
        self.history = llm.ChatContext()
        self.history.add_message(role="system", content=instructions())
        self.memory = Memory()
        self.state = CallTools()
        self.registry = self.state.registry()
        self.idle = idle_seconds if idle_seconds is not None else settings.call_idle_seconds
        self.closed = asyncio.Event()
        self._active: asyncio.Task | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._first = True
        self.voice = False
        self.hindi = False
        self.review: Review | None = None
        self.played_review: UUID | None = None
        self._arm()

    @classmethod
    def start(cls) -> "Call":
        return cls(build_providers(settings))

    async def __aenter__(self) -> "Call":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    def _arm(self) -> None:
        if self._timer:
            self._timer.cancel()
        if not self.closed.is_set():
            self._timer = asyncio.get_running_loop().call_later(
                self.idle, lambda: asyncio.create_task(self.aclose())
            )

    def touch(self) -> None:
        """Keep a call alive during speech even before the first transcript."""
        if self._active is None or self._active.done():
            self._arm()

    async def interrupt(self) -> None:
        """Stop only the current response. Keep completed tool results."""
        task = self._active
        if task and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def aclose(self) -> None:
        """Disconnect hook, also used by context exit and idle expiry."""
        if self.closed.is_set():
            return
        self.closed.set()
        if self._timer:
            self._timer.cancel()
        await self.interrupt()
        self.history.items.clear()
        self.review = None
        self.played_review = None
        self.memory = Memory()
        self.state.clear()
        self.registry.clear()
        if self.providers:
            await self.providers.aclose()
            self.providers = None

    def open_voice(self, name: str | None) -> str:
        """Record the proactive greeting without inventing a customer turn."""
        self.voice = True
        if not self._first or self.closed.is_set():
            return ""
        self._first = False
        message = f"Hi, I'm Arya at {name}. How can I help?" if name else "Hi, I'm Arya. How can I help?"
        self.history.add_message(role="assistant", content=message)
        return message

    async def stream(self, text: str, *, confirmation_id: UUID | None = None) -> AsyncIterator[str]:
        """Stream one turn. Only a trusted host may supply a reviewed confirmation ID."""
        if self.closed.is_set():
            raise RuntimeError("Call ended")
        if self._active and not self._active.done():
            raise RuntimeError("Interrupt the previous response first")
        text = text.strip()
        if not text:
            return
        self.state.approved = None
        if confirmation_id is not None:
            self.state.approve(confirmation_id)
        if self._timer:
            self._timer.cancel()
        queue = asyncio.Queue()
        task = asyncio.create_task(self._turn(text, queue.put_nowait))
        self._active = task

        def finished(done: asyncio.Task) -> None:
            queue.put_nowait(None)
            if self._active is done:
                self._arm()

        task.add_done_callback(finished)
        try:
            while (part := await queue.get()) is not None:
                if task.cancelled() or self.closed.is_set():
                    break
                yield part
        finally:
            if self._active is task:
                await self.interrupt()
                self._active = None
                self._arm()

    async def _execute(self, call: llm.FunctionToolCall, group: str) -> None:
        result = await self.state.invoke(self.registry, call.name, call.arguments)
        self.memory.remember(call, result)
        self.history.items.extend([
            llm.FunctionCall(name=call.name, call_id=call.call_id, arguments=call.arguments,
                             group_id=group, extra=call.extra or {}),
            llm.FunctionCallOutput(name=call.name, call_id=call.call_id,
                                   output=result_text(result),
                                   is_error=not result["success"]),
        ])

    async def _review_message(self) -> str:
        try:
            self.review = await review(self.state.pending, self.hindi)
            return self.review.message
        except ToolError as error:
            self.state.decline()
            return error.message

    async def _turn(self, text: str, send: Callable[[str], None]) -> None:
        started = perf_counter()
        first = True
        attempts = self.providers.attempts if self.providers else 0
        tools_before = self.state.tool_count
        rounds = 0
        action_result = None
        self.hindi = caller_hindi(text, self.hindi)
        self.history.items[0] = self.history.items[0].model_copy(update={"content": [instructions(self.hindi)]})
        unavailable = ("अभी जवाब नहीं दे पा रही हूँ। कृपया फिर कोशिश करें।"
                       if self.hindi else UNAVAILABLE)

        def emit(part: str) -> None:
            nonlocal first
            if first:
                log.info("first_token_ms=%.1f", (perf_counter() - started) * 1000)
                first = False
            send(part)

        def reply(message: str) -> None:
            self.history.add_message(role="assistant", content=message)
            emit(message)

        try:
            greeting = HELLO.match(text) if self._first else None
            self._first = False
            if greeting:
                self.history.add_message(role="user", content=greeting.group().strip())
                info = await self.state.invoke(self.registry, "get_hotel_info", '{"topic":"name"}')
                name = info["data"].get("name")
                if name:
                    reply(f"Hi, I'm Arya, AI receptionist for {name}. How can I help you?")
                else:
                    reply("Hi, I'm Arya. How can I help you?")
                text = text[greeting.end():].strip()
                if not text:
                    return
                emit(" ")
            self.history.add_message(role="user", content=text)
            self.memory.trim(self.history)
            previous, self.review = self.review, None
            self.played_review = None
            if previous and not self.state.approved:
                if decision(text) == "approve":
                    # Interrupted or failed audio cannot grant consent. Replay the exact review.
                    self.review = previous
                    reply(previous.message)
                    return
                callback = self.state.pending and self.state.pending.name == "create_callback_request"
                self.state.decline()
                if decision(text) == "decline":
                    if callback:
                        self.memory.followup = ""
                        reply("कॉलबैक का अनुरोध नहीं भेजा गया।" if previous.hindi else "No callback requested.")
                        return
                    self.memory.searches.pop(self.memory.kind, None)
                    reply("बुकिंग नहीं की गई।" if previous.hindi else "No booking made.")
                    return
            if self.voice and HELLO.fullmatch(text):
                reply("जी, बताइए।" if self.hindi else "How can I help?")
                return
            if action := self.state.approved:
                if previous and previous.request_id == action.request_id:
                    self.state.total = previous.amount
                # Execute the exact reviewed operation, never model-reconstructed arguments.
                await self._execute(llm.FunctionToolCall(
                    name=action.name, arguments=action.request.model_dump_json(),
                    call_id=uuid4().hex), uuid4().hex)
                action_result = self.state.results[-1][1]
                if self.voice and previous:
                    if action.name == "create_callback_request":
                        if not action_result["success"]:
                            self.state.decline()
                            reply(action_result["message"])
                        elif action_result["data"]["duplicate"]:
                            reply("कॉलबैक का अनुरोध पहले से दर्ज है।" if previous.hindi
                                  else "This callback request is already on file.")
                        else:
                            reply("कॉलबैक का अनुरोध दर्ज हो गया है।" if previous.hindi
                                  else "Your callback request has been recorded.")
                        return
                    if action_result["success"]:
                        ref = action_result["data"]["booking"]["booking_reference"]
                        reply(("बुकिंग हो गई।" if previous.hindi else "Booking confirmed.") + f" Reference: {ref}")
                    else:
                        self.state.decline()
                        reply(action_result["message"])
                    return
                if not self.providers:
                    reply(action_result["message"])
                    return
            if not action_result and (answer := await faq(text, self.hindi, self.state, self.registry)):
                reply(answer)
                return
            if comparing(text):
                result = await self.state.invoke(self.registry, "get_room_types", "{}")
                if answer := comparison(text, result["data"].get("room_types", []), self.hindi):
                    reply(answer)
                    return
            if not self.providers:
                reply(unavailable)
                return
            prepared = contact_booking(self.history) if self.voice and not previous else None
            if prepared:
                await self._execute(prepared, uuid4().hex)
                if self.state.pending:
                    reply(await self._review_message())
                    return
            if self.voice and not previous and decision(text) == "approve":
                last = self.history.items[-2]
                if (isinstance(last, llm.ChatMessage) and last.role == "assistant" and not last.interrupted
                        and (last.text_content or "").rstrip().endswith("?")
                        and re.search(r"call[ -]?back|कॉल\s*बैक", last.text_content or "", re.I)):
                    self.memory.followup = "create_callback_request"
            self.memory.collect(self.history, text)
            selected = self.memory.select(text, self.state, self.registry)
            calls_left = MAX_CALLS
            for _ in range(MAX_ROUNDS):
                calls = []
                chunks = []
                response = Reply(self.hindi if self.voice else None)
                complete = False
                requested = perf_counter()
                waiting_for_event = True
                try:
                    async with asyncio.timeout(self.providers.timeout * len(self.providers.models) + 15):
                        rounds += 1
                        async with self.providers.chat(
                            chat_ctx=self.memory.context(self.history, self.state), tools=selected
                        ) as stream:
                            async for chunk in stream:
                                if waiting_for_event and chunk.has_response():
                                    waiting_for_event = False
                                    log.info("llm_first_event_ms=%.1f model=%s",
                                             (perf_counter() - requested) * 1000,
                                             self.providers.model)
                                if delta := chunk.delta:
                                    if delta.content:
                                        if part := response.feed(delta.content):
                                            chunks.append(part)
                                            emit(part)
                                        if response.asked:
                                            break
                                    calls.extend(delta.tool_calls)
                            if tail := response.finish():
                                chunks.append(tail)
                                emit(tail)
                    complete = True
                finally:
                    if chunks:
                        self.history.add_message(role="assistant", content="".join(chunks),
                                                 interrupted=not complete)
                log.info("response_provider model=%s", self.providers.model)
                # A question hands the turn back to the caller. Never run a
                # speculative tool round or append a second answer after it.
                if response.asked:
                    return
                if not calls:
                    if not chunks:
                        reply(unavailable)
                    return
                if len(calls) > calls_left:
                    break
                calls_left -= len(calls)
                group = uuid4().hex
                for call in calls:
                    await self._execute(call, group)
                if self.voice and (pending := self.state.pending) and pending.name in {
                    "create_room_booking", "create_table_booking", "create_callback_request"
                }:
                    reply(await self._review_message())
                    return
                if any(result.get("error_code") == "VERIFICATION_REQUIRED"
                       for _, result in self.state.results[-len(calls):]):
                    reply("इस बुकिंग के लिए रिसेप्शन से संपर्क करें।" if self.hindi
                          else "Please contact reception for help with this booking.")
                    return
            reply("I couldn't finish that request. Please contact reception.")
        except asyncio.CancelledError:
            log.info("response_interrupted")
            raise
        except Exception as exc:
            log.warning("response_unavailable reason=%s", type(exc).__name__)
            if not first and not action_result:
                return
            if action_result:
                reply(action_result["message"])
            else:
                reply(unavailable)
        finally:
            self.state.approved = None
            self.state.total = None
            count = self.providers.attempts - attempts if self.providers else 0
            log.info("turn_ms=%.1f llm_calls=%d rounds=%d tool_calls=%d",
                     (perf_counter() - started) * 1000, count, rounds, self.state.tool_count - tools_before)
