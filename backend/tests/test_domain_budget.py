from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from f1_strategy.domain.budget import (
    NO_USAGE,
    BudgetPeriod,
    TokenPrices,
    TokenUsage,
    charged_micro_usd,
    cost_micro_usd,
    micro_usd,
    period_end,
    period_start,
)

# Claude Opus 5.5, USD per million tokens (ADR 0022).
OPUS_PRICES = TokenPrices(Decimal(4), Decimal(5), Decimal("0.20"), Decimal(20))
ECUADOR = timezone(timedelta(hours=-5))
usages = st.builds(
    TokenUsage,
    *(st.integers(min_value=0, max_value=200_000) for _ in range(4)),
)


def test_each_kind_of_token_is_charged_at_its_own_price() -> None:
    usage = TokenUsage(
        input_tokens=1_000, cache_write_tokens=100, cache_read_tokens=10_000, output_tokens=50
    )

    assert cost_micro_usd(usage, OPUS_PRICES) == 4_000 + 500 + 2_000 + 1_000


def test_a_fraction_of_a_micro_dollar_is_charged_as_a_whole_one() -> None:
    assert cost_micro_usd(TokenUsage(0, 0, 1, 0), OPUS_PRICES) == 1
    assert cost_micro_usd(TokenUsage(0, 0, 5, 0), OPUS_PRICES) == 1
    assert cost_micro_usd(TokenUsage(0, 0, 6, 0), OPUS_PRICES) == 2


def test_no_usage_costs_nothing() -> None:
    assert cost_micro_usd(NO_USAGE, OPUS_PRICES) == 0


@given(usages, usages)
def test_usages_add_up_field_by_field(first: TokenUsage, second: TokenUsage) -> None:
    total = first + second

    assert total == TokenUsage(
        first.input_tokens + second.input_tokens,
        first.cache_write_tokens + second.cache_write_tokens,
        first.cache_read_tokens + second.cache_read_tokens,
        first.output_tokens + second.output_tokens,
    )
    assert total + NO_USAGE == total


@pytest.mark.parametrize(
    ("usd", "expected"),
    [("25", 25_000_000), ("0.75", 750_000), ("0", 0), ("0.0000001", 1)],
)
def test_a_dollar_amount_is_counted_in_micro_dollars_rounded_up(usd: str, expected: int) -> None:
    assert micro_usd(Decimal(usd)) == expected


@pytest.mark.parametrize(
    ("cost", "charged"),
    [
        pytest.param(120_000, 750_000, id="below-the-reserve"),
        pytest.param(750_000, 750_000, id="at-the-reserve"),
        pytest.param(900_000, 900_000, id="above-the-reserve"),
    ],
)
def test_an_answer_cut_short_is_charged_at_least_its_reservation(cost: int, charged: int) -> None:
    assert charged_micro_usd(cost, 750_000, interrupted=True) == charged


@given(st.integers(min_value=0, max_value=10_000_000))
def test_a_finished_answer_is_charged_what_it_cost(cost: int) -> None:
    assert charged_micro_usd(cost, 750_000, interrupted=False) == cost


@pytest.mark.parametrize(
    ("now", "day", "month"),
    [
        pytest.param(
            datetime(2026, 12, 8, 15, 30, tzinfo=UTC),
            (datetime(2026, 12, 8, tzinfo=UTC), datetime(2026, 12, 9, tzinfo=UTC)),
            (datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
            id="december",
        ),
        pytest.param(
            datetime(2026, 2, 28, 23, 59, 59, 999_999, tzinfo=UTC),
            (datetime(2026, 2, 28, tzinfo=UTC), datetime(2026, 3, 1, tzinfo=UTC)),
            (datetime(2026, 2, 1, tzinfo=UTC), datetime(2026, 3, 1, tzinfo=UTC)),
            id="last-instant-of-february",
        ),
        pytest.param(
            datetime(2026, 3, 1, tzinfo=UTC),
            (datetime(2026, 3, 1, tzinfo=UTC), datetime(2026, 3, 2, tzinfo=UTC)),
            (datetime(2026, 3, 1, tzinfo=UTC), datetime(2026, 4, 1, tzinfo=UTC)),
            id="first-instant-of-march",
        ),
        pytest.param(
            datetime(2026, 11, 30, 21, 0, tzinfo=ECUADOR),
            (datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC)),
            (datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
            id="local-evening-already-next-utc-month",
        ),
    ],
)
def test_a_period_runs_from_its_utc_start_to_the_next_one(
    now: datetime, day: tuple[datetime, datetime], month: tuple[datetime, datetime]
) -> None:
    assert (period_start(BudgetPeriod.DAY, now), period_end(BudgetPeriod.DAY, now)) == day
    assert (period_start(BudgetPeriod.MONTH, now), period_end(BudgetPeriod.MONTH, now)) == month
    assert period_end(BudgetPeriod.DAY, now).tzinfo is UTC


@given(
    st.integers(min_value=946_684_800_000_000, max_value=4_102_444_799_999_999).map(
        lambda epoch_us: datetime.fromtimestamp(epoch_us / 1_000_000, UTC)
    ),
    st.sampled_from(BudgetPeriod),
)
def test_every_time_lies_in_its_period(now: datetime, period: BudgetPeriod) -> None:
    assert period_start(period, now) <= now < period_end(period, now)
    assert period_start(period, period_end(period, now)) == period_end(period, now)


def test_a_naive_time_has_no_period() -> None:
    with pytest.raises(ValueError, match=r"^a budget's period needs a timezone-aware time$"):
        period_end(BudgetPeriod.DAY, datetime(2026, 12, 8, 12, 0))  # noqa: DTZ001 - the naive time under test
