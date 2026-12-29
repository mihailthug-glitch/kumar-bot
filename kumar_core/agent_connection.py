"""Bounded, sequential model decisions for the Android agent.

A decision is never sent to the device until the complete JSON is validated.
"""
import asyncio
import json
from .decision import parse_decision


async def choose_decision(attempts, *, total_seconds=18.0, on_selected=None):
    """Try configured providers sequentially, within one shared deadline."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + total_seconds
    for name, run, budget in attempts:
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        try:
            raw = await asyncio.wait_for(run(), min(budget, remaining))
            decision = parse_decision(raw)
            if not (decision.say.strip() or decision.actions):
                raise ValueError("empty_decision")
            if on_selected is not None:
                on_selected(name)
            return raw
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Explicit provider safety refusals must not trigger provider hopping.
            reason = str(exc).upper()
            if "SAFETY" in reason or "BLOCKED" in reason or "PROHIBITED_CONTENT" in reason:
                return json.dumps({"say": "Не могу выполнить эту команду безопасно.", "actions": [], "continue": False, "remember": []}, ensure_ascii=False)
            print(f"[Jarviss decision] {name}: {type(exc).__name__}", flush=True)
    return None
