"""The assistant's budget in Redis: the spend of each UTC day and month, the answers running and
the provider's pause (ADR 0022).

Totals are integer micro-dollars, each in a key that expires when its period ends. An answer
holds a place among the answers running until it settles, or until its place expires, measured
by the Redis server's clock like the replays' places, so a process that dies frees it.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from f1_strategy.adapters.replay_store import RedisClient
from f1_strategy.application.budget import (
    Admission,
    Admitted,
    BudgetState,
    Busy,
    Open,
    ProviderPaused,
    Spent,
)
from f1_strategy.domain.budget import BudgetPeriod, period_end, period_start

PAUSED_KEY = "assistant:paused"
RUNNING_KEY = "assistant:answers"
MILLISECONDS_PER_S = 1000


class Verdict(StrEnum):
    """What the scripts answer."""

    ADMITTED = "admitted"
    BUSY = "busy"
    OPEN = "open"
    PROVIDER = "provider"
    MONTH = "month"
    DAY = "day"


# Which limit a reservation would pass, the month's first since it resumes later; false when
# none. KEYS: paused, month, day. ARGV: reserve, month's limit, day's limit.
SPENT = f"""
local function spent()
    if redis.call('EXISTS', KEYS[1]) == 1 then
        return '{Verdict.PROVIDER}'
    end
    local reserve = tonumber(ARGV[1])
    if tonumber(redis.call('GET', KEYS[2]) or 0) + reserve > tonumber(ARGV[2]) then
        return '{Verdict.MONTH}'
    end
    if tonumber(redis.call('GET', KEYS[3]) or 0) + reserve > tonumber(ARGV[3]) then
        return '{Verdict.DAY}'
    end
    return false
end
"""

STATE = SPENT + f"return spent() or '{Verdict.OPEN}'\n"

# Also KEYS: running. ARGV: then the month's and the day's end in ms, the most answers running,
# a place's lifetime in ms and the answer's id.
ADMIT = (
    SPENT
    + f"""
local refusal = spent()
if refusal then
    return refusal
end
local now = redis.call('TIME')
local now_ms = now[1] * 1000 + math.floor(now[2] / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[4], '-inf', now_ms)
if redis.call('ZCARD', KEYS[4]) >= tonumber(ARGV[6]) then
    return '{Verdict.BUSY}'
end
redis.call('ZADD', KEYS[4], now_ms + tonumber(ARGV[7]), ARGV[8])
redis.call('INCRBY', KEYS[2], ARGV[1])
redis.call('PEXPIREAT', KEYS[2], ARGV[4])
redis.call('INCRBY', KEYS[3], ARGV[1])
redis.call('PEXPIREAT', KEYS[3], ARGV[5])
return '{Verdict.ADMITTED}'
"""
)

# A total whose period ended is gone and stays gone: INCRBY would create it without an expiry.
SETTLE = """
for i = 1, 2 do
    if redis.call('EXISTS', KEYS[i]) == 1 then
        redis.call('INCRBY', KEYS[i], ARGV[1])
    end
end
redis.call('ZREM', KEYS[3], ARGV[2])
"""

REFUSALS: dict[Verdict, Spent | ProviderPaused] = {
    Verdict.PROVIDER: ProviderPaused(),
    Verdict.MONTH: Spent(BudgetPeriod.MONTH),
    Verdict.DAY: Spent(BudgetPeriod.DAY),
}


@dataclass(frozen=True)
class BudgetLimits:
    daily_micro_usd: int
    monthly_micro_usd: int
    max_running: int
    place_s: float


class RedisBudgetLedger:
    def __init__(self, redis: RedisClient, limits: BudgetLimits) -> None:
        self._redis = redis
        self._limits = limits
        self._state = redis.register_script(STATE)
        self._admit = redis.register_script(ADMIT)
        self._settle = redis.register_script(SETTLE)

    async def admit(self, answer_id: str, reserve_micro_usd: int, now: datetime) -> Admission:
        limits = self._limits
        verdict = await self._admit(
            keys=[PAUSED_KEY, *_spend_keys(now), RUNNING_KEY],
            args=[
                *self._limit_args(reserve_micro_usd),
                _epoch_ms(period_end(BudgetPeriod.MONTH, now)),
                _epoch_ms(period_end(BudgetPeriod.DAY, now)),
                limits.max_running,
                round(limits.place_s * MILLISECONDS_PER_S),
                answer_id,
            ],
        )
        match Verdict(verdict.decode()):
            case Verdict.ADMITTED:
                return Admitted(answer_id, now)
            case Verdict.BUSY:
                return Busy()
            case refusal:
                return REFUSALS[refusal]

    async def state(self, reserve_micro_usd: int, now: datetime) -> BudgetState:
        verdict = await self._state(
            keys=[PAUSED_KEY, *_spend_keys(now)], args=self._limit_args(reserve_micro_usd)
        )
        state = Verdict(verdict.decode())
        return Open() if state is Verdict.OPEN else REFUSALS[state]

    async def settle(self, admitted: Admitted, delta_micro_usd: int) -> None:
        await self._settle(
            keys=[*_spend_keys(admitted.admitted_at), RUNNING_KEY],
            args=[delta_micro_usd, admitted.answer_id],
        )

    async def pause_provider(self, now: datetime) -> None:
        await self._redis.set(PAUSED_KEY, 1, pxat=_epoch_ms(period_end(BudgetPeriod.MONTH, now)))

    def _limit_args(self, reserve_micro_usd: int) -> list[int]:
        return [reserve_micro_usd, self._limits.monthly_micro_usd, self._limits.daily_micro_usd]


def _spend_keys(now: datetime) -> tuple[str, str]:
    """The month's total, then the day's."""
    month = period_start(BudgetPeriod.MONTH, now).strftime("%Y-%m")
    day = period_start(BudgetPeriod.DAY, now).strftime("%Y-%m-%d")
    return f"assistant:spent:month:{month}", f"assistant:spent:day:{day}"


def _epoch_ms(moment: datetime) -> int:
    return round(moment.timestamp() * MILLISECONDS_PER_S)
