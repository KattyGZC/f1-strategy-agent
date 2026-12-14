"""The assistant's routes: its status, and one question answered as a stream of typed events
(ADR 0023)."""

import asyncio
import logging
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field, StringConstraints

from f1_strategy.adapters.assistant_suggestions import SUGGESTIONS, SuggestionId
from f1_strategy.adapters.http.errors import ERROR_CODE_STATE, INTERNAL_ERROR_DETAIL, request_id
from f1_strategy.adapters.http.responses import (
    AssistantPausedResponse,
    ErrorCode,
    ErrorResponse,
    Responses,
)
from f1_strategy.adapters.http.services import (
    AssistantAvailable,
    AssistantDisabledError,
    Services,
)
from f1_strategy.adapters.simulation_bodies import (
    StintRequest,
    StrategyResponse,
    strategy_response,
)
from f1_strategy.application.budget import Admitted
from f1_strategy.application.logs import log_fields
from f1_strategy.domain.assistant import (
    AnswerError,
    AnswerEvent,
    AnswerEventKind,
    AnswerOutcome,
    ArticleSource,
    CitationEvent,
    DeclinedEvent,
    DeclineReason,
    DiscardEvent,
    DoneEvent,
    ErrorEvent,
    RowSource,
    RowTable,
    RowValue,
    SimulationSource,
    Source,
    SourceKind,
    StepEvent,
    StepStatus,
    TextEvent,
    ToolName,
)
from f1_strategy.domain.rules import RulesDocument
from f1_strategy.domain.strategy import NotModelled

# An answer's events wait here while the browser reads; the answer's limits bound how many
# it sends.
ANSWER_EVENT_BUFFER = 64

ANSWER_ERROR_DETAILS = {
    AnswerError.ANSWER_TIMEOUT: "the answer took longer than its time limit",
    AnswerError.TOOL_ROUNDS_EXCEEDED: "the answer needed more tool rounds than it may use",
    AnswerError.ANSWER_TOO_LONG: "the answer grew past its length limit",
    AnswerError.ASSISTANT_PAUSED: "the assistant is paused until its budget resets",
    AnswerError.MODEL_UNAVAILABLE: "the language model is unavailable; try again later",
    AnswerError.MODEL_REFUSED: "the language model declined to answer",
    AnswerError.INTERNAL_ERROR: INTERNAL_ERROR_DETAIL,
}

logger = logging.getLogger("f1_strategy.http")

router = APIRouter(tags=["assistant"])


class AssistantState(StrEnum):
    AVAILABLE = "available"
    PAUSED = "paused"
    DISABLED = "disabled"


class SuggestionResponse(BaseModel):
    suggestion_id: SuggestionId
    question: str


class AssistantResponse(BaseModel):
    state: AssistantState
    resumes_at: datetime | None
    question_max_chars: Annotated[
        int | None, Field(description="The longest question it takes, null when it takes none")
    ]
    suggestions: list[SuggestionResponse]


class AnswerRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StepEventBody(BaseModel):
    kind: Literal[AnswerEventKind.STEP] = AnswerEventKind.STEP
    step: int
    tool: ToolName
    status: StepStatus


class TextEventBody(BaseModel):
    kind: Literal[AnswerEventKind.TEXT] = AnswerEventKind.TEXT
    delta: str


class RowSourceBody(BaseModel):
    kind: Literal[SourceKind.ROW] = SourceKind.ROW
    table: RowTable
    session_key: int
    meeting_name: str
    year: int
    key: dict[str, int | datetime]
    values: dict[str, str | bool | int | float | datetime | None]


class SimulationSourceBody(BaseModel):
    """The request and the response of `POST /api/simulations`, beside the race's name."""

    kind: Literal[SourceKind.SIMULATION] = SourceKind.SIMULATION
    session_key: int
    meeting_name: str
    year: int
    driver_number: int | None
    strategies: list[list[StintRequest]]
    results: list[StrategyResponse]
    not_modelled: list[NotModelled]


class ArticleSourceBody(BaseModel):
    """A rule of the edition in force, as an excerpt and a link to the FIA's PDF at its page;
    the API never serves the PDF or the rule's full text (ADR 0024)."""

    kind: Literal[SourceKind.ARTICLE] = SourceKind.ARTICLE
    season: int
    document: RulesDocument
    issue: int
    revision: int
    issue_date: date
    number: str
    part: int
    title: str
    page: int
    excerpt: str
    url: str


type SourceBody = Annotated[
    RowSourceBody | SimulationSourceBody | ArticleSourceBody, Field(discriminator="kind")
]


class CitationEventBody(BaseModel):
    kind: Literal[AnswerEventKind.CITATION] = AnswerEventKind.CITATION
    number: int
    source: SourceBody | None


class DiscardEventBody(BaseModel):
    kind: Literal[AnswerEventKind.DISCARD] = AnswerEventKind.DISCARD


class DeclinedEventBody(BaseModel):
    kind: Literal[AnswerEventKind.DECLINED] = AnswerEventKind.DECLINED
    reason: DeclineReason
    suggestion_id: SuggestionId


class DoneEventBody(BaseModel):
    kind: Literal[AnswerEventKind.DONE] = AnswerEventKind.DONE
    outcome: AnswerOutcome


class ErrorEventBody(BaseModel):
    kind: Literal[AnswerEventKind.ERROR] = AnswerEventKind.ERROR
    code: ErrorCode
    detail: str
    request_id: str


type AnswerEventBody = Annotated[
    StepEventBody
    | TextEventBody
    | CitationEventBody
    | DiscardEventBody
    | DeclinedEventBody
    | DoneEventBody
    | ErrorEventBody,
    Field(discriminator="kind"),
]


def _json(schema: dict[str, object]) -> dict[str, object]:
    return {"application/json": {"schema": schema}}


def _ref(model: str) -> dict[str, object]:
    return {"$ref": f"#/components/schemas/{model}"}


# An error before the stream starts is JSON; FastAPI would file a response model under the
# route's media type, so the schema is referenced instead. The app registers
# AssistantPausedResponse, which no JSON route answers (`app.EXTRA_SCHEMAS`).
BEFORE_THE_STREAM: Responses = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {
        "description": "Invalid Request",
        "content": _json(_ref("InvalidRequestResponse")),
    },
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "Unavailable",
        "content": _json(
            {"anyOf": [_ref(AssistantPausedResponse.__name__), _ref(ErrorResponse.__name__)]}
        ),
    },
}


@router.get("/assistant")
async def read_assistant(services: Services) -> AssistantResponse:
    """Whether a question can be asked now, and the questions to suggest."""
    suggestions = [
        SuggestionResponse(suggestion_id=suggestion.suggestion_id, question=suggestion.question)
        for suggestion in SUGGESTIONS
    ]
    assistant = services.assistant
    if isinstance(assistant, AssistantAvailable):
        paused = await assistant.answers.paused()
        return AssistantResponse(
            state=AssistantState.AVAILABLE if paused is None else AssistantState.PAUSED,
            resumes_at=None if paused is None else paused.resumes_at,
            question_max_chars=assistant.question_max_chars,
            suggestions=suggestions,
        )
    return AssistantResponse(
        state=AssistantState.DISABLED,
        resumes_at=None,
        question_max_chars=None,
        suggestions=suggestions,
    )


@dataclass(frozen=True)
class Asked:
    assistant: AssistantAvailable
    admitted: Admitted
    question: str


async def _asked(body: AnswerRequest, services: Services) -> Asked:
    # A dependency, so a refused question is an error before the stream starts. An answer
    # admitted here and never streamed keeps its reservation, and its place until it expires.
    assistant = services.assistant
    if not isinstance(assistant, AssistantAvailable):
        raise AssistantDisabledError
    if len(body.question) > assistant.question_max_chars:
        raise RequestValidationError([_too_long(assistant.question_max_chars)])
    return Asked(assistant, await assistant.answers.admit(), body.question)


@router.post("/answers", response_class=EventSourceResponse, responses=BEFORE_THE_STREAM)
async def answer_question(
    asked: Annotated[Asked, Depends(_asked)], request: Request
) -> AsyncIterator[AnswerEventBody | ServerSentEvent]:
    """Answers one question about the races of the clean model. Each event's SSE `event` is its
    `kind`; the stream ends after `done` or `error`. Events have no id: a lost connection means
    asking again. The question is trimmed, and sent to the model providers, never stored."""
    # The models in the annotation are what `data` holds; they put the event schemas in the
    # OpenAPI document, which a ServerSentEvent alone would leave out.
    events: asyncio.Queue[AnswerEvent] = asyncio.Queue(maxsize=ANSWER_EVENT_BUFFER)
    answering = asyncio.create_task(_answer(asked, events))
    try:
        while True:
            event = await events.get()
            body = _body(event)
            if isinstance(body, ErrorEventBody):
                request.scope.setdefault("state", {})[ERROR_CODE_STATE] = body.code
            yield ServerSentEvent(raw_data=body.model_dump_json(), event=body.kind)
            if isinstance(body, DoneEventBody | ErrorEventBody):
                return
    finally:
        answering.cancel()
        await asyncio.wait((answering,))


async def _answer(asked: Asked, events: asyncio.Queue[AnswerEvent]) -> None:
    """The stream must end with `done` or `error` once it started, so a failure of the answer
    becomes an `internal_error` event, logged under the request's id."""
    try:
        await asked.assistant.answers.answer(asked.admitted, asked.question, events.put)
    except Exception:
        logger.exception("answer_failed", extra=log_fields())
        await events.put(ErrorEvent(AnswerError.INTERNAL_ERROR))


def _body(event: AnswerEvent) -> AnswerEventBody:
    match event:
        case TextEvent() | CitationEvent() | DiscardEvent():
            return _prose_body(event)
        case StepEvent(step, tool, step_status):
            return StepEventBody(step=step, tool=tool, status=step_status)
        case DeclinedEvent(reason, suggestion_id):
            return DeclinedEventBody(reason=reason, suggestion_id=SuggestionId(suggestion_id))
        case DoneEvent(outcome):
            return DoneEventBody(outcome=outcome)
        case _:
            return ErrorEventBody(
                code=ErrorCode(event.code),
                detail=ANSWER_ERROR_DETAILS[event.code],
                request_id=request_id(),
            )


def _prose_body(
    event: TextEvent | CitationEvent | DiscardEvent,
) -> TextEventBody | CitationEventBody | DiscardEventBody:
    match event:
        case TextEvent(delta):
            return TextEventBody(delta=delta)
        case CitationEvent(number, source):
            return CitationEventBody(
                number=number, source=None if source is None else _source(source)
            )
        case _:
            return DiscardEventBody()


def _source(source: Source) -> SourceBody:
    if isinstance(source, SimulationSource):
        return _simulation(source)
    if isinstance(source, ArticleSource):
        return _article(source)
    return _row(source)


def _article(source: ArticleSource) -> ArticleSourceBody:
    edition = source.edition
    return ArticleSourceBody(
        season=edition.season,
        document=edition.document,
        issue=edition.issue,
        revision=edition.revision,
        issue_date=edition.issue_date,
        number=source.number,
        part=source.part,
        title=source.title,
        page=source.page,
        excerpt=source.excerpt,
        url=source.url,
    )


def _simulation(source: SimulationSource) -> SimulationSourceBody:
    return SimulationSourceBody(
        session_key=source.session_key,
        meeting_name=source.meeting_name,
        year=source.year,
        driver_number=source.driver_number,
        strategies=[
            [StintRequest.model_validate(stint, from_attributes=True) for stint in stints]
            for stints in source.strategies
        ],
        results=[strategy_response(result) for result in source.results],
        not_modelled=list(source.not_modelled),
    )


def _row(source: RowSource) -> RowSourceBody:
    return RowSourceBody(
        table=source.table,
        session_key=source.session_key,
        meeting_name=source.meeting_name,
        year=source.year,
        key=dict(source.key),
        values=_numbers(source.values),
    )


def _numbers(
    values: Mapping[str, RowValue],
) -> dict[str, str | bool | int | float | datetime | None]:
    """The API's numbers are JSON numbers; a Decimal of the clean model is sent as a float."""
    return {
        name: float(value) if isinstance(value, Decimal) else value
        for name, value in values.items()
    }


def _too_long(max_chars: int) -> dict[str, object]:
    return {
        "type": "string_too_long",
        "loc": ("body", "question"),
        "msg": f"String should have at most {max_chars} characters",
        "input": None,
        "ctx": {"max_length": max_chars},
    }
