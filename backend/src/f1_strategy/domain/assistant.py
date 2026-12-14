"""The assistant's answer as a stream of typed events, and the sources it cites (ADR 0023).

A source holds what a tool returned in this answer, so opening a citation needs no other request.
Only a source recorded in the answer's ledger can be cited (ADR 0021).
"""

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from f1_strategy.domain.clean import Weather
from f1_strategy.domain.rules import RuleChunk, RuleEdition
from f1_strategy.domain.strategy import NotModelled, StrategyResult, StrategyStint

SIMULATION_ID_HEX_DIGITS = 12
ELLIPSIS = "…"
# The word a cut ends inside, with the blanks before it.
_CUT_WORD = re.compile(r"\s+\S*\Z")


class ToolName(StrEnum):
    FIND_RACES = "find_races"
    RACE_RESULTS = "race_results"
    DRIVER_STRATEGY = "driver_strategy"
    LAP_TIMES = "lap_times"
    RACE_CONTROL = "race_control"
    WEATHER = "weather"
    SEARCH_RULES = "search_rules"
    SIMULATE_STRATEGIES = "simulate_strategies"
    DECLINE_QUESTION = "decline_question"


class AnswerEventKind(StrEnum):
    STEP = "step"
    TEXT = "text"
    CITATION = "citation"
    DISCARD = "discard"
    DECLINED = "declined"
    DONE = "done"
    ERROR = "error"


class StepStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    EMPTY = "empty"
    REJECTED = "rejected"
    FAILED = "failed"


class DeclineReason(StrEnum):
    FUTURE_RACE = "future_race"
    LIVE_DATA = "live_data"
    SEASON_NOT_LOADED = "season_not_loaded"
    NOT_FORMULA_1 = "not_formula_1"
    OTHER = "other"


class AnswerOutcome(StrEnum):
    ANSWERED = "answered"
    DECLINED = "declined"


class AnswerError(StrEnum):
    """Why an answer ended early; each is also a value of the API's `ErrorCode`."""

    ANSWER_TIMEOUT = "answer_timeout"
    TOOL_ROUNDS_EXCEEDED = "tool_rounds_exceeded"
    ANSWER_TOO_LONG = "answer_too_long"
    ASSISTANT_PAUSED = "assistant_paused"
    MODEL_UNAVAILABLE = "model_unavailable"
    MODEL_REFUSED = "model_refused"
    INTERNAL_ERROR = "internal_error"


class SourceKind(StrEnum):
    ROW = "row"
    SIMULATION = "simulation"
    ARTICLE = "article"


class RowTable(StrEnum):
    SESSION = "session"
    SESSION_RESULT = "session_result"
    STARTING_GRID = "starting_grid"
    STINT = "stint"
    PIT = "pit"
    LAP = "lap"
    RACE_CONTROL = "race_control"
    WEATHER = "weather"


type RowKey = int | datetime
type RowValue = str | int | float | Decimal | bool | datetime | None


@dataclass(frozen=True)
class RowSource:
    """`key` holds the row's primary key after `session_key`, in the table's column order."""

    table: RowTable
    session_key: int
    meeting_name: str
    year: int
    key: Mapping[str, RowKey]
    values: Mapping[str, RowValue]


@dataclass(frozen=True)
class SimulationSource:
    """The strategies asked for and the simulator's answer, `results` in their order."""

    session_key: int
    meeting_name: str
    year: int
    driver_number: int | None
    strategies: tuple[tuple[StrategyStint, ...], ...]
    results: tuple[StrategyResult, ...]
    not_modelled: tuple[NotModelled, ...]


@dataclass(frozen=True)
class ArticleSource:
    """A rule of one edition as the search returned it: the API shows an excerpt and links the
    FIA's own PDF at its page, never the full text (ADR 0024)."""

    edition: RuleEdition
    number: str
    part: int
    title: str
    page: int
    excerpt: str

    @property
    def url(self) -> str:
        return f"{self.edition.url}#page={self.page}"


type Source = RowSource | SimulationSource | ArticleSource


def article_source(edition: RuleEdition, chunk: RuleChunk, excerpt_max_chars: int) -> ArticleSource:
    return ArticleSource(
        edition=edition,
        number=chunk.number,
        part=chunk.part,
        title=chunk.title,
        page=chunk.page,
        excerpt=excerpt(chunk.text, excerpt_max_chars),
    )


def excerpt(text: str, max_chars: int) -> str:
    """The text whole when it fits; otherwise the whole words that fit and an ellipsis, or a
    cut word when the first one alone does not fit."""
    if len(text) <= max_chars:
        return text
    head = text[: max_chars - len(ELLIPSIS)]
    if not text[len(head)].isspace():
        head = _CUT_WORD.sub("", head) or head
    return head.rstrip() + ELLIPSIS


@dataclass(frozen=True)
class StepEvent:
    step: int
    tool: ToolName
    status: StepStatus


@dataclass(frozen=True)
class TextEvent:
    delta: str


@dataclass(frozen=True)
class CitationEvent:
    """`source` is sent the first time its number appears, and None after."""

    number: int
    source: Source | None


@dataclass(frozen=True)
class DiscardEvent:
    """The prose sent so far belongs to turns that went on to call tools: the reader drops it
    and its citations, and the next citation is numbered 1 again."""


@dataclass(frozen=True)
class DeclinedEvent:
    reason: DeclineReason
    suggestion_id: str


@dataclass(frozen=True)
class DoneEvent:
    outcome: AnswerOutcome


@dataclass(frozen=True)
class ErrorEvent:
    code: AnswerError


type AnswerEvent = (
    StepEvent | TextEvent | CitationEvent | DiscardEvent | DeclinedEvent | DoneEvent | ErrorEvent
)


def source_id(source: Source) -> str:
    """The id a tool result block carries, and the model's citations name. A simulation is
    named by its request, so the same request in one answer is one source: the simulator is
    deterministic, and its answer is the same."""
    if isinstance(source, ArticleSource):
        return ":".join((SourceKind.ARTICLE, source.edition.key, source.number, str(source.part)))
    if isinstance(source, SimulationSource):
        return f"{SourceKind.SIMULATION}:{_request_digest(source)}"
    parts = (str(source.session_key), *(_key_part(value) for value in source.key.values()))
    return ":".join((SourceKind.ROW, source.table, *parts))


def spaced_readings(readings: Iterable[Weather], gap: timedelta) -> tuple[Weather, ...]:
    """The earliest reading, then each next one at least `gap` after the last one kept."""
    kept: list[Weather] = []
    for reading in sorted(readings, key=lambda reading: reading.date):
        if not kept or reading.date - kept[-1].date >= gap:
            kept.append(reading)
    return tuple(kept)


def _request_digest(source: SimulationSource) -> str:
    strategies = "|".join(
        ",".join(
            f"{stint.compound}/{stint.laps}/{stint.tyre_age_at_start_laps}" for stint in stints
        )
        for stints in source.strategies
    )
    request = f"{source.session_key};{source.driver_number};{strategies}"
    return hashlib.sha256(request.encode()).hexdigest()[:SIMULATION_ID_HEX_DIGITS]


def _key_part(value: RowKey) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


class CitationLedger:
    """The sources the tools returned in one answer, and the numbers they are cited by."""

    def __init__(self) -> None:
        self._sources: dict[str, Source] = {}
        self._numbers: dict[str, int] = {}

    def record(self, source: Source) -> None:
        self._sources.setdefault(source_id(source), source)

    def cite(self, cited_id: str) -> CitationEvent | None:
        """None when no tool returned the source in this answer."""
        source = self._sources.get(cited_id)
        if source is None:
            return None
        number = self._numbers.get(cited_id)
        if number is not None:
            return CitationEvent(number, None)
        number = len(self._numbers) + 1
        self._numbers[cited_id] = number
        return CitationEvent(number, source)

    def discard_numbers(self) -> None:
        """The prose that cited them was discarded; the sources stay citable."""
        self._numbers.clear()
