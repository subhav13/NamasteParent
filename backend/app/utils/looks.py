"""Trying again what is safe to try again: a request that only reads.

A request that spends is sent once. Losing the answer to a look is different: the work has been
paid for, and one bad moment must not throw it away.
"""

import asyncio
import time


class Transient(RuntimeError):
    """A failure that the next try may not meet: the network, or the service having a bad moment."""


def passing(status: int) -> bool:
    return status == 429 or status >= 500


async def look(read, every: float, deadline: float):
    """Try a request that only reads until it answers or the time is up. Never one that spends."""
    while True:
        try:
            return await read()
        except Transient:  # a look is tried again
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(every)
