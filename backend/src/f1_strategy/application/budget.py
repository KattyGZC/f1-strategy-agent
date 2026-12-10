"""The assistant's budget: an answer is admitted against the spend of the UTC day and month and
the answers running at once, then logged on one line and charged what it cost when it ends, for
any reason (ADR 0022)."""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from f1_strategy.application.assistant import AnswerMeter, AnswerQuestion, EventSink
from f1_strategy.application.logs import log_fields
from f1_strategy.domain.assistant import AnswerError, AnswerEvent, DoneEvent, ErrorEvent
from f1_strategy.domain.budget import (
    MICRO_USD_PER_USD,
    BudgetPeriod,
    TokenPrices,
    charged_micro_usd,
    cost_micro_usd,
    period_end,
)

# Enough to spot a question asked again, too short to stand for its text (ADR 0022).
QUESTION_DIGEST_HEX = 12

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

    def monotonic_s(self) -> float: ...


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
        meter = AnswerMeter()
        end = _End()
        started_s = self._clock.monotonic_s()

        async def watched(event: AnswerEvent) -> None:
            if isinstance(event, DoneEvent | ErrorEvent):
                end.event = event
            await emit(event)

        try:
            await self._answer(question, watched, meter)
        except Exception:
            end.event = ErrorEvent(AnswerError.INTERNAL_ERROR)
            raise
        finally:
            cost = cost_micro_usd(meter.usage, self._policy.prices)
            duration_s = self._clock.monotonic_s() - started_s
            logger.info("answer", extra=_answer_fields(question, meter, end, cost, duration_s))
            await self._settle(admitted, meter, cost)

    async def _settle(self, admitted: Admitted, meter: AnswerMeter, cost: int) -> None:
        reserve = self._policy.reserve_micro_usd
        if cost > reserve:
            fields = log_fields(cost_micro_usd=cost, reserve_micro_usd=reserve)
            logger.warning("answer_over_reserve", extra=fields)
        charged = charged_micro_usd(cost, reserve, interrupted=meter.turn_open)
        await self._ledger.settle(admitted, charged - reserve)
        if meter.spend_limit_reached:
            await self._ledger.pause_provider(self._clock.utc_now())


@dataclass
class _End:
    """How the answer ended; None while it runs, and after its caller cancelled it."""

    event: DoneEvent | ErrorEvent | None = None


def _answer_fields(
    question: str, meter: AnswerMeter, end: _End, cost: int, duration_s: float
) -> dict[str, dict[str, object]]:
    """Never the question's text: its length and the start of its SHA-256 (ADR 0022)."""
    usage = meter.usage
    digest = hashlib.sha256(question.encode()).hexdigest()[:QUESTION_DIGEST_HEX]
    return log_fields(
        outcome=end.event.outcome if isinstance(end.event, DoneEvent) else None,
        code=end.event.code if isinstance(end.event, ErrorEvent) else None,
        tools=list(meter.tools),
        rounds=meter.rounds,
        input_tokens=usage.input_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=cost / MICRO_USD_PER_USD,
        duration_ms=round(duration_s * 1000, 1),
        question_chars=len(question),
        question_sha256=digest,
    )


def _resumes_at(refusal: Spent | ProviderPaused, now: datetime) -> datetime | None:
    return period_end(refusal.period, now) if isinstance(refusal, Spent) else None
