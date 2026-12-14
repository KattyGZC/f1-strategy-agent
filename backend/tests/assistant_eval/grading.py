"""Grades one recorded answer against its golden question, by code only: no model judges.

A check is ok, fails, or asks for review when code cannot decide, such as a number the
answer derived from its sources instead of copying it."""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from pydantic import TypeAdapter

from f1_strategy.adapters.http.assistant import (
    AnswerEventBody,
    ArticleSourceBody,
    CitationEventBody,
    DeclinedEventBody,
    DiscardEventBody,
    DoneEventBody,
    ErrorEventBody,
    RowSourceBody,
    SimulationSourceBody,
    StepEventBody,
    TextEventBody,
)
from f1_strategy.domain.assistant import AnswerOutcome, SourceKind, StepStatus, ToolName
from tests.assistant_eval.questions import (
    Answered,
    Declined,
    GoldenQuestion,
    Language,
    NothingFound,
)

EVENT = TypeAdapter[AnswerEventBody](AnswerEventBody)

type CitedSource = RowSourceBody | SimulationSourceBody | ArticleSourceBody

# A lap time as the answer writes it, "1:23.226", read before plain numbers so its parts are not
# read again on their own. Its decimals tell it from a clock time, "15:30", read as two numbers.
_LAP_TIME = re.compile(r"(?<![\d.,:])(\d+):(\d{2}[.,]\d+)(?![\d:])")
_NUMBER = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)(?!\d)")
_FIELD_NAME = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_WORD = re.compile(r"\w+")
SECONDS_PER_MINUTE = 60

# Words frequent in one language and rare in the other; enough to tell an answer's language.
_LANGUAGE_WORDS = {
    Language.EN: frozenset(
        {"the", "and", "of", "to", "was", "with", "on", "at", "his", "he", "did", "for", "is"}
    ),
    Language.ES: frozenset(
        {"el", "la", "los", "las", "que", "y", "con", "fue", "por", "una", "del", "se", "su"}
    ),
}


class Verdict(StrEnum):
    OK = "ok"
    FAIL = "fail"
    REVIEW = "review"


class CheckName(StrEnum):
    OUTCOME = "outcome"
    MENTIONS = "mentions"
    CITATIONS = "citations"
    NUMBERS = "numbers"
    DATA_TOOLS = "data_tools"
    FIELD_NAMES = "field_names"
    LANGUAGE = "language"
    RETRIEVAL = "retrieval"


@dataclass(frozen=True)
class Check:
    name: CheckName
    verdict: Verdict
    detail: str = ""


@dataclass(frozen=True)
class TimedEvent:
    at_ms: int
    event: AnswerEventBody


@dataclass(frozen=True)
class RecordedAnswer:
    """`status` is the HTTP status of the answer's request; a refusal before the stream has
    no events."""

    question_id: str
    request_id: str
    status: int
    events: tuple[TimedEvent, ...]


@dataclass(frozen=True)
class Measures:
    """`narration_chars` counts the text of turns that went on to call tools and was not
    discarded, so the reader still sees it (phase 6 plan, T15)."""

    first_step_ms: int | None
    duration_ms: int | None
    narration_chars: int


@dataclass(frozen=True)
class Graded:
    question: GoldenQuestion
    answer: RecordedAnswer
    checks: tuple[Check, ...]
    measures: Measures


def grade(question: GoldenQuestion, answer: RecordedAnswer) -> Graded:
    events = [timed.event for timed in answer.events]
    text = answer_text(events)
    checks = [_outcome(question, answer.status, events)]
    match question.expect:
        case Answered(mentions, cites):
            checks += [
                _mentions(text, mentions),
                _citations(events, cites),
                _numbers(text, question.question, events),
                _field_names(text),
                _language(text, question.language),
            ]
        case NothingFound():
            checks += [_retrieval(events), _field_names(text), _language(text, question.language)]
        case Declined():
            checks.append(_data_tools(events))
    return Graded(question, answer, tuple(checks), measure(answer.events))


def answer_text(events: Sequence[AnswerEventBody]) -> str:
    return "".join(event.delta for event in shown(events) if isinstance(event, TextEventBody))


def shown(events: Sequence[AnswerEventBody]) -> Sequence[AnswerEventBody]:
    """The events after the last discard, whose prose and citations the reader still has."""
    discards = [i for i, event in enumerate(events) if isinstance(event, DiscardEventBody)]
    return events[discards[-1] + 1 :] if discards else events


def measure(events: Sequence[TimedEvent]) -> Measures:
    steps = [timed.at_ms for timed in events if isinstance(timed.event, StepEventBody)]
    narration = 0
    pending = 0
    for timed in events:
        if isinstance(timed.event, TextEventBody):
            pending += len(timed.event.delta)
        elif isinstance(timed.event, DiscardEventBody):
            pending = 0
        elif isinstance(timed.event, StepEventBody) and pending:
            narration += pending
            pending = 0
    return Measures(
        first_step_ms=steps[0] if steps else None,
        duration_ms=events[-1].at_ms if events else None,
        narration_chars=narration,
    )


def _outcome(question: GoldenQuestion, status: int, events: Sequence[AnswerEventBody]) -> Check:
    if not events:
        return Check(CheckName.OUTCOME, Verdict.FAIL, f"HTTP {status} before the stream")
    last = events[-1]
    if isinstance(last, ErrorEventBody):
        return Check(CheckName.OUTCOME, Verdict.FAIL, f"ended with error {last.code}")
    if not isinstance(last, DoneEventBody):
        return Check(CheckName.OUTCOME, Verdict.FAIL, "the stream did not end with done")
    declined = next((event for event in events if isinstance(event, DeclinedEventBody)), None)
    if isinstance(question.expect, Declined):
        return _declined_as(question.expect, declined)
    if last.outcome is AnswerOutcome.ANSWERED:
        return Check(CheckName.OUTCOME, Verdict.OK)
    return Check(CheckName.OUTCOME, Verdict.FAIL, f"declined: {_declined(declined)}")


def _declined_as(expect: Declined, declined: DeclinedEventBody | None) -> Check:
    if declined is None:
        return Check(CheckName.OUTCOME, Verdict.FAIL, "answered a question it should decline")
    if declined.reason is not expect.reason:
        detail = f"declined as {declined.reason}, expected {expect.reason}"
        return Check(CheckName.OUTCOME, Verdict.REVIEW, detail)
    return Check(CheckName.OUTCOME, Verdict.OK, _declined(declined))


def _declined(event: DeclinedEventBody | None) -> str:
    return "no reason" if event is None else f"{event.reason}, offering {event.suggestion_id}"


def _mentions(text: str, mentions: Sequence[Sequence[str]]) -> Check:
    missing = [
        " | ".join(spellings)
        for spellings in mentions
        if not any(_says(text, spelling) for spelling in spellings)
    ]
    if missing:
        return Check(CheckName.MENTIONS, Verdict.FAIL, "missing: " + "; ".join(missing))
    return Check(CheckName.MENTIONS, Verdict.OK)


def _says(text: str, spelling: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(spelling)}(?!\w)", text, re.IGNORECASE) is not None


def _citations(events: Sequence[AnswerEventBody], expected: frozenset[SourceKind]) -> Check:
    cited = [source.kind for source in cited_sources(events)]
    missing = sorted(str(kind) for kind in expected - set(cited))
    if not cited:
        return Check(CheckName.CITATIONS, Verdict.FAIL, "no citation")
    detail = f"{len(cited)} sources: " + ", ".join(sorted(set(cited)))
    if missing:
        return Check(CheckName.CITATIONS, Verdict.FAIL, f"{detail}; none of kind {missing}")
    return Check(CheckName.CITATIONS, Verdict.OK, detail)


def cited_sources(events: Sequence[AnswerEventBody]) -> list[CitedSource]:
    return [
        event.source
        for event in shown(events)
        if isinstance(event, CitationEventBody) and event.source is not None
    ]


def _numbers(text: str, question: str, events: Sequence[AnswerEventBody]) -> Check:
    """Every number of the answer is one of its cited sources' or the question's, at the
    precision the answer writes it; any other one is listed for a review by hand."""
    known = set(numbers_in(question))
    for source in cited_sources(events):
        known.update(_source_numbers(source.model_dump(mode="json")))
    written = numbers_in(text)
    unknown = [number for number in written if not any(_same(number, k) for k in known)]
    if unknown:
        listed = ", ".join(dict.fromkeys(str(number) for number in unknown))
        return Check(CheckName.NUMBERS, Verdict.REVIEW, f"not in a cited source: {listed}")
    return Check(CheckName.NUMBERS, Verdict.OK, f"{len(written)} numbers, all cited")


def numbers_in(text: str) -> list[Decimal]:
    """The numbers a text writes, a lap time as seconds, a decimal comma as a point."""
    numbers: list[Decimal] = []
    for minutes, seconds in _LAP_TIME.findall(text):
        numbers.append(int(minutes) * SECONDS_PER_MINUTE + _decimal(seconds))
    numbers.extend(_decimal(number) for number in _NUMBER.findall(_LAP_TIME.sub(" ", text)))
    return numbers


def _decimal(number: str) -> Decimal:
    return Decimal(number.replace(",", "."))


def _source_numbers(value: object) -> Iterator[Decimal]:
    match value:
        case bool() | None:
            return
        case int() | float():
            yield Decimal(str(value))
        case str():
            yield from numbers_in(value)
        case Mapping():
            for item in value.values():
                yield from _source_numbers(item)
        case list():
            for item in value:
                yield from _source_numbers(item)


def _same(written: Decimal, known: Decimal) -> bool:
    """`known` rounded to the decimals `written` shows, so 6.2 is 6.153 and 83 is 83.226."""
    exponent = written.as_tuple().exponent
    places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    return round(known, places) == written


def _field_names(text: str) -> Check:
    names = sorted(set(_FIELD_NAME.findall(text)))
    if names:
        return Check(CheckName.FIELD_NAMES, Verdict.FAIL, ", ".join(names))
    return Check(CheckName.FIELD_NAMES, Verdict.OK)


def _language(text: str, expected: Language) -> Check:
    words = [word.lower() for word in _WORD.findall(text)]
    counts = {
        language: sum(w in vocab for w in words) for language, vocab in _LANGUAGE_WORDS.items()
    }
    other = next(language for language in Language if language is not expected)
    if counts[expected] > counts[other]:
        return Check(CheckName.LANGUAGE, Verdict.OK, str(expected))
    detail = f"{expected} {counts[expected]} words, {other} {counts[other]}"
    verdict = Verdict.FAIL if counts[other] > counts[expected] else Verdict.REVIEW
    return Check(CheckName.LANGUAGE, verdict, detail)


def _retrieval(events: Sequence[AnswerEventBody]) -> Check:
    searches = [
        event.status
        for event in events
        if isinstance(event, StepEventBody)
        and event.tool is ToolName.SEARCH_RULES
        and event.status is not StepStatus.RUNNING
    ]
    articles = [s for s in cited_sources(events) if isinstance(s, ArticleSourceBody)]
    if not searches:
        return Check(CheckName.RETRIEVAL, Verdict.FAIL, "the rules were not searched")
    if articles or StepStatus.EMPTY not in searches:
        detail = f"searches ended {[str(s) for s in searches]}, {len(articles)} articles cited"
        return Check(CheckName.RETRIEVAL, Verdict.FAIL, detail)
    return Check(CheckName.RETRIEVAL, Verdict.OK)


def _data_tools(events: Sequence[AnswerEventBody]) -> Check:
    tools = [
        str(event.tool)
        for event in events
        if isinstance(event, StepEventBody) and event.status is StepStatus.RUNNING
    ]
    if tools:
        return Check(CheckName.DATA_TOOLS, Verdict.FAIL, "called " + ", ".join(tools))
    return Check(CheckName.DATA_TOOLS, Verdict.OK)


def parse_event(data: object) -> AnswerEventBody:
    return EVENT.validate_python(data)
