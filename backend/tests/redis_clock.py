"""Waiting on the Redis server's clock, the one that decides when a key or a place expires.

A test that sleeps on its own clock flakes when the Redis clock lags it, as a loaded Docker VM's
can (#41). Waiting until the server's own `TIME` has passed the deadline makes expiry certain.
"""

import asyncio
import time

from redis.asyncio import Redis

MILLISECONDS_PER_S = 1000
# How long the test's clock waits for the server's, past the time asked, before it fails loud.
LAG_ALLOWED_S = 10


async def _server_ms(redis: Redis) -> int:
    seconds, microseconds = await redis.time()
    return seconds * MILLISECONDS_PER_S + microseconds // MILLISECONDS_PER_S


async def until_server_passes(redis: Redis, seconds: float) -> None:
    """Returns once the server's clock is more than `seconds` past the moment of the call.

    Redis expires a key when its clock is past the expiry, and a place whose score is at or
    before it; a deadline read after the key was set is at or after both.
    """
    deadline_ms = await _server_ms(redis) + round(seconds * MILLISECONDS_PER_S)
    give_up_s = time.monotonic() + seconds + LAG_ALLOWED_S
    while (now_ms := await _server_ms(redis)) <= deadline_ms:
        if time.monotonic() > give_up_s:
            raise TimeoutError(f"the Redis clock stayed {deadline_ms - now_ms} ms short")
        await asyncio.sleep((deadline_ms - now_ms + 1) / MILLISECONDS_PER_S)
