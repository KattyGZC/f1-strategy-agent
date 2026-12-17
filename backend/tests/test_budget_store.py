import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path

import anyio
import pytest
from redis.asyncio import Redis
from testcontainers.community.redis import PingWaitStrategy, RedisContainer

from f1_strategy.adapters.budget_store import (
    PAUSED_KEY,
    RUNNING_KEY,
    BudgetLimits,
    RedisBudgetLedger,
)
from f1_strategy.application.budget import Admitted, Busy, Open, ProviderPaused, Spent
from f1_strategy.domain.budget import BudgetPeriod
from tests.redis_clock import until_server_passes

pytestmark = pytest.mark.anyio

# The stack's own configuration of the assistant's Redis (ADR 0029).
ASSISTANT_REDIS_CONFIG = Path(__file__).resolve().parents[2] / "infra" / "assistant-redis.conf"
CONFIG_IN_CONTAINER = "/usr/local/etc/redis/redis.conf"

# In the future, so that a period's end is still ahead of the Redis server's clock.
NOW = datetime(2031, 12, 8, 15, 30, tzinfo=UTC)
DAY_KEY = "assistant:spent:day:2031-12-08"
MONTH_KEY = "assistant:spent:month:2031-12"
RESERVE = 750_000
LIMITS = BudgetLimits(
    daily_micro_usd=2_000_000, monthly_micro_usd=25_000_000, max_running=4, place_s=60
)


@pytest.fixture
async def redis(redis_server_uri: str) -> AsyncIterator[Redis]:
    client = Redis.from_url(redis_server_uri)
    await client.flushdb()
    yield client
    await client.aclose()


def ledger(redis: Redis, **limits: float) -> RedisBudgetLedger:
    values = {**LIMITS.__dict__, **limits}
    return RedisBudgetLedger(
        redis,
        BudgetLimits(
            daily_micro_usd=int(values["daily_micro_usd"]),
            monthly_micro_usd=int(values["monthly_micro_usd"]),
            max_running=int(values["max_running"]),
            place_s=values["place_s"],
        ),
    )


async def spent(redis: Redis, key: str) -> int | None:
    value = await redis.get(key)
    return None if value is None else int(value)


async def admit_all(budget: RedisBudgetLedger, count: int, now: datetime = NOW) -> list[object]:
    return [await budget.admit(f"answer-{index}", RESERVE, now) for index in range(count)]


async def test_an_admitted_answer_reserves_against_the_day_and_the_month(redis: Redis) -> None:
    budget = ledger(redis)

    assert await budget.admit("answer-1", RESERVE, NOW) == Admitted("answer-1", NOW)
    assert await spent(redis, DAY_KEY) == RESERVE
    assert await spent(redis, MONTH_KEY) == RESERVE
    assert await redis.zrange(RUNNING_KEY, 0, -1) == [b"answer-1"]


async def test_each_total_expires_when_its_utc_period_ends(redis: Redis) -> None:
    await ledger(redis).admit("answer-1", RESERVE, NOW)

    assert await redis.pexpiretime(DAY_KEY) == datetime(2031, 12, 9, tzinfo=UTC).timestamp() * 1000
    assert await redis.pexpiretime(MONTH_KEY) == datetime(2032, 1, 1, tzinfo=UTC).timestamp() * 1000


async def test_the_day_refuses_a_reservation_that_would_pass_its_limit(redis: Redis) -> None:
    budget = ledger(redis)

    verdicts = await admit_all(budget, 3)

    assert verdicts[:2] == [Admitted("answer-0", NOW), Admitted("answer-1", NOW)]
    assert verdicts[2] == Spent(BudgetPeriod.DAY)
    assert await budget.state(RESERVE, NOW) == Spent(BudgetPeriod.DAY)
    assert await spent(redis, DAY_KEY) == 2 * RESERVE
    assert await redis.zcard(RUNNING_KEY) == 2


async def test_a_reservation_that_reaches_a_limit_exactly_is_admitted(redis: Redis) -> None:
    budget = ledger(redis, daily_micro_usd=2 * RESERVE)

    assert await admit_all(budget, 2) == [Admitted("answer-0", NOW), Admitted("answer-1", NOW)]
    assert await budget.state(RESERVE, NOW) == Spent(BudgetPeriod.DAY)


async def test_the_month_is_reported_before_the_day_when_both_are_spent(redis: Redis) -> None:
    budget = ledger(redis, daily_micro_usd=RESERVE, monthly_micro_usd=RESERVE)

    assert await admit_all(budget, 2) == [Admitted("answer-0", NOW), Spent(BudgetPeriod.MONTH)]
    assert await budget.state(RESERVE, NOW) == Spent(BudgetPeriod.MONTH)


async def test_a_new_utc_day_starts_from_nothing_within_the_same_month(redis: Redis) -> None:
    budget = ledger(redis, daily_micro_usd=RESERVE)
    last_instant = datetime(2031, 12, 8, 23, 59, 59, 999_000, tzinfo=UTC)
    midnight = datetime(2031, 12, 9, tzinfo=UTC)

    assert await admit_all(budget, 2, last_instant) == [
        Admitted("answer-0", last_instant),
        Spent(BudgetPeriod.DAY),
    ]
    assert await budget.admit("answer-9", RESERVE, midnight) == Admitted("answer-9", midnight)
    assert await spent(redis, "assistant:spent:day:2031-12-09") == RESERVE
    assert await spent(redis, MONTH_KEY) == 2 * RESERVE


async def test_a_new_utc_month_starts_from_nothing(redis: Redis) -> None:
    budget = ledger(redis, monthly_micro_usd=RESERVE)
    new_year = datetime(2032, 1, 1, tzinfo=UTC)

    assert await admit_all(budget, 2, datetime(2031, 12, 31, 23, 0, tzinfo=UTC)) == [
        Admitted("answer-0", datetime(2031, 12, 31, 23, 0, tzinfo=UTC)),
        Spent(BudgetPeriod.MONTH),
    ]
    assert await budget.state(RESERVE, new_year) == Open()
    assert await budget.admit("answer-9", RESERVE, new_year) == Admitted("answer-9", new_year)
    assert await spent(redis, "assistant:spent:month:2032-01") == RESERVE


async def test_answers_past_the_most_running_are_busy_and_reserve_nothing(redis: Redis) -> None:
    budget = ledger(redis, max_running=2, daily_micro_usd=10 * RESERVE)

    verdicts = await admit_all(budget, 3)

    assert verdicts[2] == Busy()
    assert await spent(redis, DAY_KEY) == 2 * RESERVE
    assert await budget.state(RESERVE, NOW) == Open()


async def test_answers_reserving_at_once_never_pass_a_limit_together(redis: Redis) -> None:
    budget = ledger(redis, daily_micro_usd=2 * RESERVE)

    verdicts = await asyncio.gather(
        *(budget.admit(f"answer-{index}", RESERVE, NOW) for index in range(6))
    )

    assert sum(isinstance(verdict, Admitted) for verdict in verdicts) == 2
    assert [verdict for verdict in verdicts if not isinstance(verdict, Admitted)] == [
        Spent(BudgetPeriod.DAY)
    ] * 4
    assert await spent(redis, DAY_KEY) == 2 * RESERVE


async def test_settling_replaces_the_reservation_with_the_cost_and_frees_the_place(
    redis: Redis,
) -> None:
    budget = ledger(redis, max_running=1)
    admitted = Admitted("answer-1", NOW)
    await budget.admit("answer-1", RESERVE, NOW)

    await budget.settle(admitted, 120_000 - RESERVE)

    assert await spent(redis, DAY_KEY) == 120_000
    assert await spent(redis, MONTH_KEY) == 120_000
    assert await budget.admit("answer-2", RESERVE, NOW) == Admitted("answer-2", NOW)


async def test_a_cost_above_the_reservation_adds_what_it_passed(redis: Redis) -> None:
    budget = ledger(redis)
    await budget.admit("answer-1", RESERVE, NOW)

    await budget.settle(Admitted("answer-1", NOW), 900_000 - RESERVE)

    assert await spent(redis, DAY_KEY) == 900_000


async def test_settling_after_the_period_ended_leaves_its_total_gone(redis: Redis) -> None:
    budget = ledger(redis)
    await budget.admit("answer-1", RESERVE, NOW)
    await redis.delete(DAY_KEY)

    await budget.settle(Admitted("answer-1", NOW), 900_000 - RESERVE)

    assert await redis.exists(DAY_KEY) == 0
    assert await spent(redis, MONTH_KEY) == 900_000


async def test_the_place_of_an_answer_that_never_settled_expires(redis: Redis) -> None:
    budget = ledger(redis, max_running=1, place_s=0.2)
    await budget.admit("answer-1", RESERVE, NOW)
    assert await budget.admit("answer-2", RESERVE, NOW) == Busy()

    await until_server_passes(redis, 0.2)

    assert await budget.admit("answer-3", RESERVE, NOW) == Admitted("answer-3", NOW)


async def test_the_providers_limit_pauses_until_the_end_of_the_utc_month(redis: Redis) -> None:
    budget = ledger(redis)

    await budget.pause_provider(NOW)

    assert await budget.state(RESERVE, NOW) == ProviderPaused()
    assert await budget.admit("answer-1", RESERVE, NOW) == ProviderPaused()
    assert await spent(redis, DAY_KEY) is None
    assert await redis.pexpiretime(PAUSED_KEY) == (
        datetime(2032, 1, 1, tzinfo=UTC).timestamp() * 1000
    )


@pytest.fixture
def assistant_redis() -> Iterator[RedisContainer]:
    container = RedisContainer("redis:8").with_volume_mapping(
        ASSISTANT_REDIS_CONFIG, CONFIG_IN_CONTAINER
    )
    with container.with_command(["redis-server", CONFIG_IN_CONTAINER]) as started:
        yield started


def address(container: RedisContainer) -> str:
    return f"redis://127.0.0.1:{container.get_exposed_port(container.port)}/0"


def restart(container: RedisContainer) -> None:
    container.get_wrapped_container().restart()
    PingWaitStrategy().wait_until_ready(container)


async def test_the_spend_survives_a_restart_of_the_assistant_redis(
    assistant_redis: RedisContainer,
) -> None:
    before = Redis.from_url(address(assistant_redis))
    budget = ledger(before)
    admitted = await budget.admit("answer-1", RESERVE, NOW)
    assert isinstance(admitted, Admitted)
    await budget.settle(admitted, -500_000)
    await before.aclose()

    await anyio.to_thread.run_sync(restart, assistant_redis)

    after = Redis.from_url(address(assistant_redis))
    assert [await spent(after, DAY_KEY), await spent(after, MONTH_KEY)] == [250_000, 250_000]
    await after.aclose()
