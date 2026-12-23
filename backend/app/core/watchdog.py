"""Ends a process that stands still.

A regular expression cannot be interrupted, and while it works nothing else in the process does: no sign of
life, no other task, no answer to a request to stop. ``test_hostile_texts.py`` keeps our own rules quick, but
nobody can promise that no text will ever hang them. So the process ends itself, Docker starts a new one, and
a task that does this three times counts as failed (``MAX_ATTEMPTS`` of the supervisor).
"""

import asyncio
import faulthandler

FROZEN_AFTER_S = 300.0  # loading the model on a slow computer must fit in


async def end_if_frozen(after_s: float = FROZEN_AFTER_S) -> None:
    """Runs for as long as the worker lives. The timer is Python's own and works outside of the interpreter.

    Before the end it writes into the log which function hung. That shows names of files and lines, no text.
    """
    try:
        while True:
            faulthandler.dump_traceback_later(after_s, exit=True)
            await asyncio.sleep(after_s / 4)
    finally:
        faulthandler.cancel_dump_traceback_later()
