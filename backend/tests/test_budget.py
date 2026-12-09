import asyncio
import logging
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from f1_strategy.application.assistant import (
    AnswerQuestion,
    SpendLimitReachedError,
    StopReason,
    TextDelta,
    ToolNotOfferedError,
    TurnEnd,
)
from f1_strategy.application.budget import (
    Admitted,
    AssistantBusyError,
    AssistantPausedError,
    BudgetedAnswers,
    BudgetPolicy,
    BudgetState,
    Busy,
    Open,
    Paused,
    ProviderPaused,
    Spent,
)
from f1_strategy.application.logs import FIELDS
from f1_strategy.domain.assistant import AnswerEvent
from f1_strategy.domain.budget import BudgetPeriod, TokenPrices, TokenUsage
from tests.assistant_fakes import (
    LIMITS,
    NOW,
    QUESTION,
    USAGE,
    FakeDecline,
    FakeLedger,
    FakeModel,
    FixedClock,
    ModelScript,
    Stall,
    strategy_call,
    tool_turn,
)

pytestmark = pytest.mark.anyio

ADMITTED = Admitted("answer-1", NOW)
RESERVE = 750_000
# One micro-dollar per token of each kind, so a usage's cost is its sum.
POLICY = BudgetPolicy(RESERVE, TokenPrices(Decimal(1), Decimal(1), Decimal(1), Decimal(1)))
CHEAP = TokenUsage(input_tokens=100_000, cache_write_tokens=0, cache_read_tokens=0, output_tokens=0)
DEAR = TokenUsage(input_tokens=900_000, cache_write_tokens=0, cache_read_tokens=0, output_tokens=0)


def cost(usage: TokenUsage) -> int:
    return (
        usage.input_tokens
        + usage.cache_write_tokens
        + usage.cache_read_tokens
        + usage.output_tokens
    )


def budgeted(
    ledger: FakeLedger, script: ModelScript | None = None
) -> tuple[BudgetedAnswers, FakeModel]:
    model = FakeModel(script or [])
    answer = AnswerQuestion(model, (), FakeDecline([]), model.timer, LIMITS)
    return BudgetedAnswers(answer, ledger, FixedClock(), POLICY, lambda: "answer-1"), model


async def ignore(_: AnswerEvent) -> None:
    pass


@pytest.mark.parametrize(
    ("state", "paused"),
    [
        pytest.param(Open(), None, id="open"),
        pytest.param(
            Spent(BudgetPeriod.DAY), Paused(datetime(2026, 12, 9, tzinfo=UTC)), id="day-spent"
        ),
        pytest.param(
            Spent(BudgetPeriod.MONTH), Paused(datetime(2027, 1, 1, tzinfo=UTC)), id="month-spent"
        ),
        pytest.param(ProviderPaused(), Paused(None), id="provider"),
    ],
)
async def test_the_assistant_is_paused_until_its_spent_period_ends(
    state: BudgetState, paused: Paused | None
) -> None:
    ledger = FakeLedger(None if isinstance(state, Open) else state)
    answers, _ = budgeted(ledger)

    assert await answers.paused() == paused
    assert ledger.asked == [(RESERVE, NOW)]


async def test_an_admitted_answer_reserves_the_policys_amount_now() -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger)

    assert await answers.admit() == ADMITTED
    assert ledger.admitted == [("answer-1", RESERVE, NOW)]


async def test_an_answer_with_no_place_is_refused_as_busy() -> None:
    answers, _ = budgeted(FakeLedger(Busy()))

    with pytest.raises(AssistantBusyError):
        await answers.admit()


@pytest.mark.parametrize(
    ("refusal", "resumes_at"),
    [
        pytest.param(Spent(BudgetPeriod.DAY), datetime(2026, 12, 9, tzinfo=UTC), id="day"),
        pytest.param(Spent(BudgetPeriod.MONTH), datetime(2027, 1, 1, tzinfo=UTC), id="month"),
        pytest.param(ProviderPaused(), None, id="provider"),
    ],
)
async def test_an_answer_past_the_budget_is_refused_with_when_it_resumes(
    refusal: Spent | ProviderPaused, resumes_at: datetime | None
) -> None:
    answers, _ = budgeted(FakeLedger(refusal))

    with pytest.raises(AssistantPausedError) as refused:
        await answers.admit()

    assert refused.value.resumes_at == resumes_at


async def test_a_finished_answer_is_charged_what_its_turns_cost() -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger, [[TextDelta("Once."), TurnEnd(StopReason.END_TURN, CHEAP)]])

    await answers.answer(ADMITTED, QUESTION, ignore)

    assert ledger.settled == [(ADMITTED, 100_000 - RESERVE)]
    assert ledger.paused_at == []


async def test_an_answer_that_costs_more_than_its_reservation_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger, [[TurnEnd(StopReason.END_TURN, DEAR)]])

    with caplog.at_level(logging.WARNING, logger="f1_strategy.assistant"):
        await answers.answer(ADMITTED, QUESTION, ignore)

    assert ledger.settled == [(ADMITTED, 900_000 - RESERVE)]
    assert [(record.message, record.__dict__[FIELDS]) for record in caplog.records] == [
        ("answer_over_reserve", {"cost_micro_usd": 900_000, "reserve_micro_usd": RESERVE})
    ]


async def test_an_answer_within_its_reservation_logs_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    exact = TokenUsage(RESERVE, 0, 0, 0)
    answers, _ = budgeted(FakeLedger(), [[TurnEnd(StopReason.END_TURN, exact)]])

    with caplog.at_level(logging.WARNING, logger="f1_strategy.assistant"):
        await answers.answer(ADMITTED, QUESTION, ignore)

    assert caplog.records == []


async def test_an_answer_that_timed_out_inside_a_turn_is_charged_its_reservation() -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger, [Stall()])

    await answers.answer(ADMITTED, QUESTION, ignore)

    assert ledger.settled == [(ADMITTED, 0)]


async def test_an_answer_cancelled_by_its_caller_is_still_settled() -> None:
    ledger = FakeLedger()
    answers, model = budgeted(ledger, [Stall()])
    task = asyncio.create_task(answers.answer(ADMITTED, QUESTION, ignore))
    await model.timer.expired.wait()

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert ledger.settled == [(ADMITTED, 0)]


async def test_an_answer_that_failed_between_turns_releases_its_reservation() -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger, [tool_turn(strategy_call())])

    with pytest.raises(ToolNotOfferedError):
        await answers.answer(ADMITTED, QUESTION, ignore)

    assert ledger.settled == [(ADMITTED, cost(USAGE) - RESERVE)]


async def test_an_answer_that_failed_inside_a_turn_keeps_its_reservation() -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger, [[TextDelta("Norris")]])

    with pytest.raises(RuntimeError, match="without a TurnEnd"):
        await answers.answer(ADMITTED, QUESTION, ignore)

    assert ledger.settled == [(ADMITTED, 0)]


async def test_the_providers_limit_pauses_the_assistant_and_charges_nothing_more() -> None:
    ledger = FakeLedger()
    answers, _ = budgeted(ledger, [SpendLimitReachedError("limit")])

    await answers.answer(ADMITTED, QUESTION, ignore)

    assert ledger.settled == [(ADMITTED, -RESERVE)]
    assert ledger.paused_at == [NOW]
