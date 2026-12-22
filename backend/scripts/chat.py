"""Run with python -m scripts.chat. No LiveKit room or audio devices required."""
import argparse
import asyncio
import logging
from collections.abc import Callable

from app.agent.session import Call


async def terminal(factory: Callable[[], Call] = Call.start, *, allow_writes: bool = False) -> None:
    print("Arya text console. /status /pending /decline /new /quit")
    if allow_writes:
        print("Writes enabled. Review /pending before using /confirm <id>.")
    while True:
        async with factory() as call:
            if not call.providers:
                print("No model keys configured. The initial greeting still works.")
            while True:
                try:
                    text = (await asyncio.to_thread(input, "You> ")).strip()
                except EOFError:
                    return
                if text == "/quit":
                    return
                if text == "/new" or call.closed.is_set():
                    print("Starting a fresh call.")
                    break
                if not text:
                    continue
                if text == "/status":
                    model = call.providers.model if call.providers else "unavailable"
                    print(f"Model: {model} | Messages: {len(call.history.messages()) - 1} | "
                          f"Tools: {len(call.state.results)} | Pending: {bool(call.state.pending)}")
                    continue
                if text == "/decline":
                    call.state.decline()
                    print("Pending approval cleared.")
                    continue
                pending = call.state.pending
                if text == "/pending":
                    if pending:
                        print(pending.name, pending.request.model_dump_json(exclude_none=True))
                        if allow_writes:
                            print(f"To approve these details, type /confirm {pending.request_id}")
                    else:
                        print("No pending action.")
                    continue
                approval = None
                if text.startswith("/confirm"):
                    if not allow_writes or not pending or text != f"/confirm {pending.request_id}":
                        print("Approval unavailable. Review /pending and check write mode.")
                        continue
                    approval = pending.request_id
                    text = "I approve the reviewed details."
                elif text.startswith("/"):
                    print("Unknown command.")
                    continue
                print("Arya> ", end="", flush=True)
                async for part in call.stream(text, confirmation_id=approval):
                    print(part, end="", flush=True)
                print()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Arya text console")
    parser.add_argument("--allow-writes", action="store_true",
                        help="Enable explicit approval of real database changes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR, format="%(name)s %(message)s")
    logging.getLogger("arya").setLevel(logging.INFO)
    try:
        await terminal(allow_writes=args.allow_writes)
    finally:
        from sys import modules
        if session := modules.get("app.db.session"):
            await session.engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
