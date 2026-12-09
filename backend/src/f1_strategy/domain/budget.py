"""What an answer costs and when a period of the assistant's budget ends (ADR 0022).

Money is counted in integer micro-dollars, so totals add up exactly. A price in USD per million
tokens is also micro-dollars per token.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from enum import StrEnum

MICRO_USD_PER_USD = 1_000_000
MONTHS_PER_YEAR = 12


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    output_tokens: int

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            self.input_tokens + other.input_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.output_tokens + other.output_tokens,
        )


NO_USAGE = TokenUsage(0, 0, 0, 0)


@dataclass(frozen=True)
class TokenPrices:
    input_per_mtok_usd: Decimal
    cache_write_per_mtok_usd: Decimal
    cache_read_per_mtok_usd: Decimal
    output_per_mtok_usd: Decimal


class BudgetPeriod(StrEnum):
    DAY = "day"
    MONTH = "month"


def micro_usd(usd: Decimal) -> int:
    """Rounded up, like every amount the budget counts: it never counts less than was spent."""
    return _rounded_up(usd * MICRO_USD_PER_USD)


def cost_micro_usd(usage: TokenUsage, prices: TokenPrices) -> int:
    return _rounded_up(
        usage.input_tokens * prices.input_per_mtok_usd
        + usage.cache_write_tokens * prices.cache_write_per_mtok_usd
        + usage.cache_read_tokens * prices.cache_read_per_mtok_usd
        + usage.output_tokens * prices.output_per_mtok_usd
    )


def charged_micro_usd(cost: int, reserve: int, *, interrupted: bool) -> int:
    """A model turn cut short reports no usage, so an answer that ended inside one is charged
    at least its reservation."""
    return max(cost, reserve) if interrupted else cost


def period_start(period: BudgetPeriod, now: datetime) -> datetime:
    """The UTC midnight that opened the day, or the first day of the month."""
    utc = _utc(now)
    day = datetime(utc.year, utc.month, utc.day, tzinfo=UTC)
    return day if period is BudgetPeriod.DAY else day.replace(day=1)


def period_end(period: BudgetPeriod, now: datetime) -> datetime:
    start = period_start(period, now)
    if period is BudgetPeriod.DAY:
        return start + timedelta(days=1)
    if start.month == MONTHS_PER_YEAR:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


def _utc(now: datetime) -> datetime:
    if now.utcoffset() is None:
        raise ValueError("a budget's period needs a timezone-aware time")
    return now.astimezone(UTC)


def _rounded_up(amount: Decimal) -> int:
    return int(amount.to_integral_value(rounding=ROUND_CEILING))
