"""The assistant's budget: an answer is admitted against the spend of the UTC day and month and
the answers running at once, then charged what it cost when it ends, for any reason (ADR 0022)."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from f1_strategy.application.assistant import AnswerQuestion, EventSink, SpendMeter
from f1_strategy.application.logs import log_fields
from f1_strategy.domain.budget import (
    BudgetPeriod,
    TokenPrices,
    charged_micro_usd,
    cost_micro_usd,
    period_end,
)

logger = logging.getLogger("f1_strategy.assistant")


@dataclass(frozen=True)
class Admitted:
    """`admitted_at` names the day and the month the answer reserved against."""

    answer_id: str
    admitted_at: datetime


@dataclass(frozen=True)
class Busy:
    pass


@dataclass(frozen=True)
class Spent:
    period: BudgetPeriod


@dataclass(frozen=True)
class ProviderPaused:
    pass


@dataclass(frozen=True)
class Open:
    pass


type Admission = Admitted | Busy | Spent | ProviderPaused
type BudgetState = Open | Spent | ProviderPaused


class BudgetLedger(Protocol):
    async def admit(self, answer_id: str, reserve_micro_usd: int, now: datetime) -> Admission:
        """Reserves against the day and the month and takes a place among the answers running,
        in one step: nothing is held unless the answer is admitted. A spent month is reported
        before a spent day, since it resumes later."""
        ...

    async def state(self, reserve_micro_usd: int, now: datetime) -> BudgetState:
        """What `admit` would answer now, the places of the answers running aside."""
        ...

    async def settle(self, admitted: Admitted, delta_micro_usd: int) -> None:
        """Adds `delta_micro_usd` to the totals the answer reserved against and frees its place."""
        ...

    async def pause_provider(self, now: datetime) -> None:
        """Pauses the assistant until the end of the UTC month."""
        ...


class Clock(Protocol):
    def utc_now(self) -> datetime: ...


@dataclass(frozen=True)
class BudgetPolicy:
    reserve_micro_usd: int
    prices: TokenPrices


@dataclass(frozen=True)
class Paused:
    """`resumes_at` is None when the provider's limit paused it: the provider gives no time."""

    resumes_at: datetime | None


class AssistantBusyError(Exception):
    def __init__(self) -> None:
        super().__init__("too many answers are running at once; try again shortly")


class AssistantPausedError(Exception):
    def __init__(self, resumes_at: datetime | None) -> None:
        super().__init__("the assistant is paused until its budget resets")
        self.resumes_at = resumes_at


class BudgetedAnswers:
    def __init__(
        self,
        answer: AnswerQuestion,
        ledger: BudgetLedger,
        clock: Clock,
        policy: BudgetPolicy,
        new_answer_id: Callable[[], str],
    ) -> None:
        self._answer = answer
        self._ledger = ledger
        self._clock = clock
        self._policy = policy
        self._new_answer_id = new_answer_id

    async def paused(self) -> Paused | None:
        """None when a question would be admitted now, if a place is free."""
        now = self._clock.utc_now()
        state = await self._ledger.state(self._policy.reserve_micro_usd, now)
        if isinstance(state, Open):
            return None
        return Paused(_resumes_at(state, now))

    async def admit(self) -> Admitted:
        """Raises `AssistantBusyError` or `AssistantPausedError` when the answer cannot start."""
        now = self._clock.utc_now()
        admission = await self._ledger.admit(
            self._new_answer_id(), self._policy.reserve_micro_usd, now
        )
        match admission:
            case Admitted():
                return admission
            case Busy():
                raise AssistantBusyError
            case _:
                raise AssistantPausedError(_resumes_at(admission, now))

    async def answer(self, admitted: Admitted, question: str, emit: EventSink) -> None:
        meter = SpendMeter()
        try:
            await self._answer(question, emit, meter)
        finally:
            await self._settle(admitted, meter)

    async def _settle(self, admitted: Admitted, meter: SpendMeter) -> None:
        reserve = self._policy.reserve_micro_usd
        cost = cost_micro_usd(meter.usage, self._policy.prices)
        if cost > reserve:
            fields = log_fields(cost_micro_usd=cost, reserve_micro_usd=reserve)
            logger.warning("answer_over_reserve", extra=fields)
        charged = charged_micro_usd(cost, reserve, interrupted=meter.turn_open)
        await self._ledger.settle(admitted, charged - reserve)
        if meter.spend_limit_reached:
            await self._ledger.pause_provider(self._clock.utc_now())


def _resumes_at(refusal: Spent | ProviderPaused, now: datetime) -> datetime | None:
    return period_end(refusal.period, now) if isinstance(refusal, Spent) else None
