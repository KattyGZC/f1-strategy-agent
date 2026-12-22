import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import Request
from fastapi.sse import ServerSentEvent
from fastapi.testclient import TestClient
from pydantic import SecretStr

from f1_strategy.adapters.assistant_suggestions import SUGGESTIONS
from f1_strategy.adapters.assistant_tools import DeclineQuestion
from f1_strategy.adapters.http.app import create_app
from f1_strategy.adapters.http.assistant import (
    ANSWER_ERROR_DETAILS,
    Asked,
    TextEventBody,
    answer_question,
)
from f1_strategy.adapters.http.responses import ErrorCode
from f1_strategy.adapters.http.services import (
    ApiServices,
    Assistant,
    AssistantAvailable,
    SystemClock,
    api_services,
)
from f1_strategy.adapters.observability import JsonFormatter
from f1_strategy.adapters.settings import ApiSettings
from f1_strategy.application.assistant import (
    AnswerQuestion,
    AnswerTools,
    Found,
    ResultBlock,
    StopReason,
    TextDelta,
    ToolCall,
    TurnEnd,
)
from f1_strategy.application.budget import (
    Admitted,
    BudgetedAnswers,
    BudgetPolicy,
    Busy,
    ProviderPaused,
    Spent,
)
from f1_strategy.application.logs import FIELDS
from f1_strategy.domain.assistant import (
    AnswerError,
    ArticleSource,
    RowSource,
    RowTable,
    SimulationSource,
    ToolName,
)
from f1_strategy.domain.budget import BudgetPeriod, TokenPrices
from f1_strategy.domain.clean import Compound
from f1_strategy.domain.rules import RuleEdition, RulesDocument
from f1_strategy.domain.strategy import StrategyStint, not_modelled, simulate
from tests.assistant_fakes import (
    LIMITS,
    NOW,
    USAGE,
    FakeLedger,
    FakeModel,
    FakeSeasons,
    FakeTimer,
    FakeTool,
    FixedClock,
    ModelScript,
    Stall,
    cite,
    decline_call,
    final_turn,
    strategy_call,
    tool_turn,
)
from tests.http.api import RACE_CALIBRATION, SESSION, error_body
from tests.images import IMAGE_SHA
from tests.simulated_race import HARD_ONLY, SOFT_THEN_HARD

QUESTION = "How many stops did Norris make at Monza 2024?"
ANSWER_ID = "answer-1"
POLICY = BudgetPolicy(750_000, TokenPrices(Decimal(4), Decimal(5), Decimal("0.20"), Decimal(20)))
# A closed stream that does not cancel its answer would wait on it for ever.
CANCEL_WITHIN_S = 5
PIT = RowSource(
    table=RowTable.PIT,
    session_key=9590,
    meeting_name="Italian Grand Prix",
    year=2024,
    key={"driver_number": 4, "lap_number": 17},
    values={
        "date": datetime(2024, 9, 1, 13, 31, tzinfo=UTC),
        "lane_duration": Decimal("24.2"),
        "stop_duration": None,
    },
)
PIT_FOUND = Found((ResultBlock(PIT, title="pit", text="lane_duration: 24.2"),), omitted_rows=0)
SUGGESTIONS_BODY = [
    {"suggestion_id": suggestion.suggestion_id, "question": suggestion.question}
    for suggestion in SUGGESTIONS
]


def available(
    script: ModelScript,
    tools: tuple[FakeTool, ...] = (),
    max_chars: int = 500,
    ledger: FakeLedger | None = None,
) -> Assistant:
    return AssistantAvailable(budgeted(FakeModel(script), tools, ledger), max_chars)


def budgeted(
    model: FakeModel, tools: tuple[FakeTool, ...] = (), ledger: FakeLedger | None = None
) -> BudgetedAnswers:
    answer = AnswerQuestion(
        model, AnswerTools(tools, DeclineQuestion(), FakeSeasons()), FakeTimer(), LIMITS
    )
    return BudgetedAnswers(answer, ledger or FakeLedger(), FixedClock(), POLICY, lambda: ANSWER_ID)


@contextmanager
def client_with(settings: ApiSettings, assistant: Assistant) -> Iterator[TestClient]:
    @asynccontextmanager
    async def services() -> AsyncIterator[ApiServices]:
        async with api_services(settings) as running:
            yield replace(running, assistant=assistant)

    options = {"loop_factory": asyncio.SelectorEventLoop}
    with TestClient(
        create_app(services, image_sha=IMAGE_SHA), backend_options=options
    ) as test_client:
        yield test_client


@dataclass(frozen=True)
class Streamed:
    request_id: str
    events: list[tuple[str, object]]


def answer_events(client: TestClient, question: str = QUESTION) -> Streamed:
    """Every event of the answer's stream, as its SSE `event` and its parsed `data`."""
    received: list[tuple[str, object]] = []
    fields: dict[str, str] = {}
    with client.stream("POST", "/api/answers", json={"question": question}) as response:
        assert response.status_code == 200, response.read()
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in [*response.iter_lines(), ""]:
            if line.startswith(":"):
                continue
            if line:
                name, _, value = line.partition(": ")
                fields[name] = value
                continue
            if fields:
                assert "id" not in fields
                received.append((fields["event"], json.loads(fields["data"])))
                fields = {}
    return Streamed(response.headers["x-request-id"], received)


def test_a_disabled_assistant_says_so_with_its_suggestions(client: TestClient) -> None:
    response = client.get("/api/assistant")

    assert response.status_code == 200
    assert response.json() == {
        "state": "disabled",
        "resumes_at": None,
        "question_max_chars": None,
        "suggestions": SUGGESTIONS_BODY,
    }


def test_an_available_assistant_says_so_with_its_question_limit(settings: ApiSettings) -> None:
    with client_with(settings, available([], max_chars=12)) as client:
        response = client.get("/api/assistant")

    assert response.json() == {
        "state": "available",
        "resumes_at": None,
        "question_max_chars": 12,
        "suggestions": SUGGESTIONS_BODY,
    }


def test_the_suggestions_are_four_to_six_with_distinct_ids() -> None:
    ids = [suggestion.suggestion_id for suggestion in SUGGESTIONS]

    assert 4 <= len(ids) <= 6
    assert len(set(ids)) == len(ids)


def test_a_question_to_a_disabled_assistant_is_refused_before_any_stream(
    client: TestClient,
) -> None:
    response = client.post("/api/answers", json={"question": QUESTION})

    assert response.status_code == 503
    assert response.json() == error_body(
        response, "assistant_disabled", "the assistant is turned off on this server"
    )


@pytest.mark.parametrize("question", ["", "   "])
def test_an_empty_question_is_rejected(settings: ApiSettings, question: str) -> None:
    with client_with(settings, available([])) as client:
        response = client.post("/api/answers", json={"question": question})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_a_question_past_its_length_is_rejected_without_echoing_it(settings: ApiSettings) -> None:
    question = "Who won? " * 3
    with client_with(settings, available([], max_chars=20)) as client:
        response = client.post("/api/answers", json={"question": f"  {question}  "})

    assert response.status_code == 422
    assert response.json() == {
        **error_body(response, "invalid_request", "the request does not match the API schema"),
        "errors": [
            {
                "loc": ["body", "question"],
                "msg": "String should have at most 20 characters",
                "type": "string_too_long",
            }
        ],
    }
    assert "Who won" not in response.text


def test_a_question_at_its_length_after_trimming_is_answered(settings: ApiSettings) -> None:
    with client_with(settings, available([final_turn(TextDelta("Yes."))], max_chars=8)) as client:
        events = answer_events(client, "  Who won?  ").events

    assert events[-1] == ("done", {"kind": "done", "outcome": "answered"})


def test_an_answer_streams_its_steps_text_and_citations_and_ends_answered(
    settings: ApiSettings,
) -> None:
    strategy = FakeTool(ToolName.DRIVER_STRATEGY, [PIT_FOUND])
    script: ModelScript = [
        [TextDelta("Let me check. "), *tool_turn(strategy_call())],
        final_turn(TextDelta("Norris stopped on lap 17."), cite(PIT), cite(PIT)),
    ]

    with client_with(settings, available(script, (strategy,))) as client:
        events = answer_events(client).events

    source = {
        "kind": "row",
        "table": "pit",
        "session_key": 9590,
        "meeting_name": "Italian Grand Prix",
        "year": 2024,
        "key": {"driver_number": 4, "lap_number": 17},
        "values": {"date": "2024-09-01T13:31:00Z", "lane_duration": 24.2, "stop_duration": None},
    }
    assert events == [
        ("text", {"kind": "text", "delta": "Let me check. "}),
        ("discard", {"kind": "discard"}),
        ("step", {"kind": "step", "step": 1, "tool": "driver_strategy", "status": "running"}),
        ("step", {"kind": "step", "step": 1, "tool": "driver_strategy", "status": "done"}),
        ("text", {"kind": "text", "delta": "Norris stopped on lap 17."}),
        ("citation", {"kind": "citation", "number": 1, "source": source}),
        ("citation", {"kind": "citation", "number": 1, "source": None}),
        ("done", {"kind": "done", "outcome": "answered"}),
    ]
    assert strategy.calls == [{"session_key": 9590, "driver_number": 4}]


@pytest.mark.usefixtures("calibrated")
def test_a_cited_simulation_holds_the_request_and_the_response_of_the_simulations_route(
    settings: ApiSettings,
) -> None:
    strategies = (SOFT_THEN_HARD, HARD_ONLY, (StrategyStint(Compound.HARD, 9, 0),))
    simulation = SimulationSource(
        session_key=SESSION,
        meeting_name="Bahrain Grand Prix",
        year=2024,
        driver_number=None,
        strategies=strategies,
        results=simulate(RACE_CALIBRATION, strategies, None),
        not_modelled=not_modelled(RACE_CALIBRATION),
    )
    found = Found((ResultBlock(simulation, title="simulation", text="total_s: 913.0"),), 0)
    tool = FakeTool(ToolName.SIMULATE_STRATEGIES, [found])
    call = ToolCall("call_1", ToolName.SIMULATE_STRATEGIES, {"session_key": SESSION})
    script: ModelScript = [tool_turn(call), final_turn(TextDelta("Hards only."), cite(simulation))]
    request = {
        "session_key": SESSION,
        "strategies": [
            [
                {"compound": stint.compound, "laps": stint.laps, "tyre_age_at_start_laps": 0}
                for stint in stints
            ]
            for stints in strategies
        ],
    }

    with client_with(settings, available(script, (tool,))) as client:
        events = answer_events(client).events
        simulated = client.post("/api/simulations", json=request).json()

    source = {
        "kind": "simulation",
        "session_key": SESSION,
        "meeting_name": "Bahrain Grand Prix",
        "year": 2024,
        "driver_number": None,
        "strategies": request["strategies"],
        **simulated,
    }
    assert events[-2:] == [
        ("citation", {"kind": "citation", "number": 1, "source": source}),
        ("done", {"kind": "done", "outcome": "answered"}),
    ]
    assert simulated["results"][2] == {
        "outcome": "rejected",
        "reason": "laps_do_not_add_up",
        "stint_number": None,
    }


def test_a_cited_article_holds_its_edition_excerpt_and_the_fia_s_page(
    settings: ApiSettings,
) -> None:
    edition = RuleEdition(
        season=2024,
        document=RulesDocument.SPORTING,
        issue=6,
        revision=2,
        issue_date=date(2024, 4, 30),
        url="https://www.fia.com/sites/default/files/issue_6_v2.pdf",
        sha256="a" * 64,
    )
    article = ArticleSource(edition, "55.3", 1, "SAFETY CAR", 41, "The safety car may…")
    found = Found((ResultBlock(article, title="article", text="The safety car may be used."),), 0)
    tool = FakeTool(ToolName.SEARCH_RULES, [found])
    call = ToolCall("call_1", ToolName.SEARCH_RULES, {"query": "safety car", "season": 2024})
    script: ModelScript = [tool_turn(call), final_turn(TextDelta("It may."), cite(article))]

    with client_with(settings, available(script, (tool,))) as client:
        events = answer_events(client).events

    assert events[-2] == (
        "citation",
        {
            "kind": "citation",
            "number": 1,
            "source": {
                "kind": "article",
                "season": 2024,
                "document": "sporting",
                "issue": 6,
                "revision": 2,
                "issue_date": "2024-04-30",
                "number": "55.3",
                "part": 1,
                "title": "SAFETY CAR",
                "page": 41,
                "excerpt": "The safety car may…",
                "url": "https://www.fia.com/sites/default/files/issue_6_v2.pdf#page=41",
            },
        },
    )


def test_a_declined_question_names_its_reason_and_suggestion(settings: ApiSettings) -> None:
    with client_with(settings, available([tool_turn(decline_call())])) as client:
        events = answer_events(client).events

    assert events == [
        (
            "declined",
            {"kind": "declined", "reason": "future_race", "suggestion_id": "norris_monza_stops"},
        ),
        ("done", {"kind": "done", "outcome": "declined"}),
    ]


def test_an_answer_cut_short_ends_with_its_code_detail_and_request_id(
    settings: ApiSettings,
) -> None:
    script: ModelScript = [[TextDelta("Norris"), TurnEnd(StopReason.MAX_TOKENS, USAGE)]]

    with client_with(settings, available(script)) as client:
        streamed = answer_events(client)

    assert streamed.events == [
        ("text", {"kind": "text", "delta": "Norris"}),
        (
            "error",
            {
                "kind": "error",
                "code": "answer_too_long",
                "detail": "the answer grew past its length limit",
                "request_id": streamed.request_id,
            },
        ),
    ]


def test_a_failure_inside_the_answer_ends_the_stream_with_an_internal_error_and_is_logged(
    settings: ApiSettings, caplog: pytest.LogCaptureFixture
) -> None:
    script: ModelScript = [[TurnEnd(StopReason.PAUSE_TURN, USAGE)]]

    with (
        caplog.at_level(logging.INFO, "f1_strategy.http"),
        client_with(settings, available(script)) as client,
    ):
        streamed = answer_events(client)

    assert streamed.events == [
        (
            "error",
            {
                "kind": "error",
                "code": "internal_error",
                "detail": "the API failed on an unexpected error; the logs hold it under this id",
                "request_id": streamed.request_id,
            },
        )
    ]
    failed = [record for record in caplog.records if record.message == "answer_failed"]
    assert len(failed) == 1
    assert failed[0].exc_info is not None
    assert "pause_turn" in str(failed[0].exc_info[1])
    requests = [record for record in caplog.records if record.message == "request"]
    assert requests[-1].__dict__[FIELDS]["code"] == "internal_error"


def test_every_answer_error_is_an_api_error_code_with_a_detail() -> None:
    assert {ErrorCode(code) for code in AnswerError} <= set(ErrorCode)
    assert set(ANSWER_ERROR_DETAILS) == set(AnswerError)


def test_an_enabled_assistant_starts_available_with_its_model(settings: ApiSettings) -> None:
    enabled = settings.model_copy(
        update={
            "assistant_enabled": True,
            "anthropic_api_key": SecretStr("sk-test"),
            "voyage_api_key": SecretStr("pa-test"),
        }
    )
    options = {"loop_factory": asyncio.SelectorEventLoop}

    with TestClient(
        create_app(lambda: api_services(enabled), image_sha=IMAGE_SHA), backend_options=options
    ) as client:
        response = client.get("/api/assistant")

    assert response.status_code == 200
    assert response.json()["state"] == "available"


@pytest.mark.anyio
async def test_a_stream_the_browser_closes_cancels_its_answer_and_model_call() -> None:
    model = FakeModel([Stall([TextDelta("Let me check. ")])])
    ledger = FakeLedger()
    assistant = AssistantAvailable(budgeted(model, ledger=ledger), question_max_chars=500)
    asked = Asked(assistant, Admitted(ANSWER_ID, NOW), QUESTION)
    received: list[object] = []
    first = asyncio.Event()

    async def read() -> None:
        async for body in answer_question(asked, Request({"type": "http"})):
            received.append(body)
            first.set()

    reading = asyncio.create_task(read())
    await first.wait()
    reading.cancel()
    async with asyncio.timeout(CANCEL_WITHIN_S):
        await asyncio.wait((reading,))

    assert received == [
        ServerSentEvent(
            raw_data=TextEventBody(delta="Let me check. ").model_dump_json(), event="text"
        )
    ]
    assert model.closed_turns == 1
    assert ledger.settled == [(Admitted(ANSWER_ID, NOW), 0)]


@pytest.mark.parametrize(
    ("refusal", "resumes_at"),
    [
        pytest.param(Spent(BudgetPeriod.DAY), "2026-12-09T00:00:00Z", id="day"),
        pytest.param(Spent(BudgetPeriod.MONTH), "2027-01-01T00:00:00Z", id="month"),
        pytest.param(ProviderPaused(), None, id="provider"),
    ],
)
def test_a_paused_assistant_says_when_it_resumes_and_refuses_questions_before_any_stream(
    settings: ApiSettings, refusal: Spent | ProviderPaused, resumes_at: str | None
) -> None:
    with client_with(settings, available([], ledger=FakeLedger(refusal))) as client:
        status = client.get("/api/assistant")
        response = client.post("/api/answers", json={"question": QUESTION})

    assert status.json() == {
        "state": "paused",
        "resumes_at": resumes_at,
        "question_max_chars": 500,
        "suggestions": SUGGESTIONS_BODY,
    }
    assert response.status_code == 503
    assert response.json() == {
        **error_body(
            response, "assistant_paused", "the assistant is paused until its budget resets"
        ),
        "resumes_at": resumes_at,
    }


def test_a_busy_assistant_is_available_but_refuses_a_question_before_any_stream(
    settings: ApiSettings,
) -> None:
    with client_with(settings, available([], ledger=FakeLedger(Busy()))) as client:
        status = client.get("/api/assistant")
        response = client.post("/api/answers", json={"question": QUESTION})

    assert status.json()["state"] == "available"
    assert response.status_code == 503
    assert response.json() == error_body(
        response, "assistant_busy", "too many answers are running at once; try again shortly"
    )


def test_a_question_past_its_length_reserves_nothing(settings: ApiSettings) -> None:
    ledger = FakeLedger()
    with client_with(settings, available([], max_chars=5, ledger=ledger)) as client:
        response = client.post("/api/answers", json={"question": QUESTION})

    assert response.status_code == 422
    assert ledger.admitted == []


def test_an_answered_question_is_charged_its_cost_in_place_of_its_reservation(
    settings: ApiSettings,
) -> None:
    ledger = FakeLedger()
    with client_with(
        settings, available([final_turn(TextDelta("Once."))], ledger=ledger)
    ) as client:
        answer_events(client)

    assert ledger.admitted == [(ANSWER_ID, 750_000, NOW)]
    # USAGE: 1200 input tokens at 4 USD and 80 output tokens at 20 USD per million.
    assert ledger.settled == [(Admitted(ANSWER_ID, NOW), 4_800 + 1_600 - 750_000)]


def test_an_enabled_assistant_with_no_budget_left_is_paused_until_midnight(
    settings: ApiSettings,
) -> None:
    enabled = settings.model_copy(
        update={
            "assistant_enabled": True,
            "anthropic_api_key": SecretStr("sk-test"),
            "voyage_api_key": SecretStr("pa-test"),
            "assistant_daily_budget_usd": Decimal(0),
        }
    )
    options = {"loop_factory": asyncio.SelectorEventLoop}

    with TestClient(
        create_app(lambda: api_services(enabled), image_sha=IMAGE_SHA), backend_options=options
    ) as client:
        status = client.get("/api/assistant").json()
        response = client.post("/api/answers", json={"question": QUESTION})

    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    assert (status["state"], status["resumes_at"]) == ("paused", f"{tomorrow}T00:00:00Z")
    assert (response.status_code, response.json()["code"]) == (503, "assistant_paused")


@pytest.fixture
def json_log() -> Iterator[io.StringIO]:
    """Every line of the app's loggers as the JSON formatter writes it, while the request runs."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("f1_strategy")
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield stream
    logger.removeHandler(handler)
    logger.setLevel(level)


def test_an_answer_is_logged_once_under_its_request_id_without_the_question_or_the_keys(
    settings: ApiSettings, json_log: io.StringIO
) -> None:
    enabled = settings.model_copy(
        update={
            "assistant_enabled": True,
            "anthropic_api_key": SecretStr("sk-ant-never-logged"),
            "voyage_api_key": SecretStr("pa-never-logged"),
        }
    )
    script: ModelScript = [final_turn(TextDelta("Once."))]

    with client_with(enabled, available(script)) as client:
        streamed = answer_events(client)

    text = json_log.getvalue()
    lines = [json.loads(line) for line in text.splitlines()]
    (answer,) = [line for line in lines if line["event"] == "answer"]
    assert answer["request_id"] == streamed.request_id
    assert (answer["outcome"], answer["code"], answer["question_chars"]) == (
        "answered",
        None,
        len(QUESTION),
    )
    for secret in (QUESTION, "Norris", "sk-ant-never-logged", "pa-never-logged"):
        assert secret not in text


def test_the_system_clock_times_an_answer_on_a_clock_that_never_goes_back() -> None:
    clock = SystemClock()

    readings_s = [clock.monotonic_s() for _ in range(3)]

    assert readings_s == sorted(readings_s)
