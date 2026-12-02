#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["unpod>=0.6.2"]
# ///
"""Place an outbound call from an Unpod number (telephony/apis/quickstart.mdx).

Env:
  UNPOD_PLATFORM_TOKEN  API token (never commit it)
  UNPOD_ORG_HANDLE      dashboard: Studio View > Settings > Copy Org Handle
  UNPOD_BASE_URL        required, e.g. https://unpod.dev

Usage:
  uv run scripts/outbound_call.py +919000000002 --from +919000000001
  uv run scripts/outbound_call.py +919000000002 --from +919000000001 \\
      --say "Hi!" --add +919000000003
"""

import argparse
import asyncio
import os
from contextlib import suppress

from unpod import AsyncClient
from unpod.telephony import CallsResource, TelephonyAPIError

POLL_SECONDS = 2


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("to", help="destination, E.164 (+91...) or SIP URI")
    p.add_argument("--from", dest="from_", required=True, help="your org number")
    p.add_argument("--say", help="text to speak once the callee answers")
    p.add_argument("--add", help="second person to bridge in once the callee answers")
    p.add_argument("--ring-timeout", type=int, default=30)
    p.add_argument("--answer-url", help="public https URL returning answer XML")
    p.add_argument("--status-url", help="public https URL for call-status webhooks")
    return p.parse_args()


async def on_answer(
    calls: CallsResource, call_id: str, args: argparse.Namespace
) -> None:
    """Speak the greeting and/or bridge in the second participant."""
    if args.say:
        await calls.speak(call_id, args.say)
    if args.add:
        leg = await calls.add_participant(
            call_id,
            args.from_,
            args.add,
            role="customer",
            idempotency_key=f"{call_id}:add",
        )
        print(f"  adding {args.add} (leg {leg.leg_id}, {leg.state})")


async def watch(calls: CallsResource, call_id: str, args: argparse.Namespace) -> None:
    """Print state changes until the call ends; run on_answer once."""
    last, answered = "initiated", False
    while last not in ("ended", None):  # an ended call comes back with no state
        await asyncio.sleep(POLL_SECONDS)
        try:
            state = (await calls.get(call_id)).state
        except TelephonyAPIError as e:  # the call is gone: missed or hung up
            print(f"  ended: {e.status_code} {e.message}")
            return
        if state == last:
            continue
        print(f"  state: {state}")
        if state == "talking" and not answered:
            answered = True
            await on_answer(calls, call_id, args)
        last = state


async def main() -> None:
    args = parse_args()
    if not os.environ.get("UNPOD_BASE_URL"):  # no default: never guess the host
        raise SystemExit("Set UNPOD_BASE_URL, e.g. https://unpod.dev")
    async with AsyncClient() as client:
        calls = client.telephony.calls
        call = await calls.create(
            args.from_,
            args.to,
            ring_timeout=args.ring_timeout,
            answer_url=args.answer_url,
            answer_method="POST" if args.answer_url else None,
            status_callback_url=args.status_url,
        )
        print(f"Call {call.call_id}: {args.from_} -> {args.to} [{call.state}]")
        try:
            await watch(calls, call.call_id, args)
        except asyncio.CancelledError:  # Ctrl+C: exit quietly
            print("Hanging up.")
        finally:  # Ctrl+C or a failed step: never leave the call up
            with suppress(TelephonyAPIError):  # the call is already over
                await calls.end(call.call_id)


if __name__ == "__main__":
    asyncio.run(main())
