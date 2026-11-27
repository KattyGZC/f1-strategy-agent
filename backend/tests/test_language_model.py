"""The Claude adapter through the real `anthropic` client, its HTTP answered from fixtures.

The streams under `fixtures/anthropic/` are written by hand in the documented event format
until a live session records them (phase 6 plan, T4); the edge cases are built inline.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
import httpx2
import pytest

from f1_strategy.adapters.assistant_suggestions import SuggestionId
from f1_strategy.adapters.language_model import (
    FAILED_TOOL_MESSAGE,
    SYSTEM_PROMPT,
    TOOL_DESCRIPTIONS,
    TRUNCATION_SOURCE,
    ClaudeModel,
    ModelOptions,
    UndescribedToolError,
)
from f1_strategy.adapters.settings import ModelEffort
from f1_strategy.application.assistant import (
    CitationDelta,
    Empty,
    Failed,
    Found,
    ModelEvent,
    ModelTurn,
    ModelUnavailableError,
    Question,
    Rejected,
    SpendLimitReachedError,
    StopReason,
    TextDelta,
    TokenUsage,
    ToolCall,
    ToolReplies,
    ToolReply,
    ToolSpec,
    TranscriptEntry,
    TurnEnd,
)
from f1_strategy.domain.assistant import ToolName
from tests.assistant_fakes import NORRIS, QUESTION, STINTS_FOUND

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic"
OPTIONS = ModelOptions("claude-opus-5-5", max_output_tokens=2048, effort=ModelEffort.MEDIUM)
STRATEGY_SPEC = ToolSpec(ToolName.DRIVER_STRATEGY, {"type": "object", "title": "strategy"})
DECLINE_SPEC = ToolSpec(ToolName.DECLINE_QUESTION, {"type": "object", "title": "decline"})
SPECS = (STRATEGY_SPEC, DECLINE_SPEC)
EPHEMERAL = {"type": "ephemeral"}
TOOL_TURN_RECORD = (
    {"type": "thinking", "thinking": "", "signature": "EuYBCkQYAiJA"},
    {"type": "text", "text": "Let me check his stints."},
    {"type": "tool_use", "id": "toolu_01", "name": "driver_strategy", "input": NORRIS},
)
STINT_SOURCE = "row:stint:9590:4:2"

type Reply = httpx2.Response | Exception


@dataclass
class FakeApi:
    """Answers each request with the next reply and keeps the request bodies."""

    replies: list[Reply]
    bodies: list[dict[str, object]] = field(default_factory=list)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        reply = self.replies[len(self.bodies) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply


def stream_of(name: str) -> httpx2.Response:
    return event_stream((FIXTURES / f"{name}.sse").read_bytes())


def event_stream(body: bytes) -> httpx2.Response:
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)


def sse(*events: dict[str, object]) -> httpx2.Response:
    lines = (f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
    return event_stream("".join(lines).encode())


def error_reply(status: int, error_type: str, message: str, code: str | None = None) -> Reply:
    error: dict[str, object] = {"type": error_type, "message": message}
    if code is not None:
        error["details"] = {"error_code": code}
    return httpx2.Response(status, json={"type": "error", "error": error})


def message_start(usage: dict[str, int] | None = None) -> dict[str, object]:
    message: dict[str, object] = {
        "id": "msg_x",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage or {"input_tokens": 10, "output_tokens": 1},
    }
    return {"type": "message_start", "message": message}


def text_block(index: int, text: str) -> list[dict[str, object]]:
    start = {"type": "text", "text": ""}
    delta = {"type": "text_delta", "text": text}
    return [
        {"type": "content_block_start", "index": index, "content_block": start},
        {"type": "content_block_delta", "index": index, "delta": delta},
    ]


def stopped(reason: str) -> list[dict[str, object]]:
    return [
        {"type": "message_delta", "delta": {"stop_reason": reason}, "usage": {"output_tokens": 9}},
        {"type": "message_stop"},
    ]


def model_over(api: FakeApi) -> ClaudeModel:
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(api)),
    )
    return ClaudeModel(client, OPTIONS)


async def one_turn(
    replies: list[Reply],
    transcript: Sequence[TranscriptEntry] = (Question(QUESTION),),
    specs: Sequence[ToolSpec] = SPECS,
) -> tuple[list[ModelEvent], FakeApi]:
    api = FakeApi(replies)
    model = model_over(api)
    events = [event async for event in model.turn(transcript, specs)]
    await model.aclose()
    return events, api


@pytest.mark.anyio
async def test_a_tool_turn_streams_its_text_then_the_call_and_ends_with_its_record() -> None:
    events, _ = await one_turn([stream_of("tool_turn")])

    assert events == [
        TextDelta("Let me check "),
        TextDelta("his stints."),
        ToolCall("toolu_01", ToolName.DRIVER_STRATEGY, NORRIS),
        TurnEnd(
            StopReason.TOOL_USE,
            TokenUsage(
                input_tokens=212, cache_write_tokens=1934, cache_read_tokens=0, output_tokens=118
            ),
            TOOL_TURN_RECORD,
        ),
    ]


@pytest.mark.anyio
async def test_a_citation_names_its_block_after_the_text_it_cites() -> None:
    events, _ = await one_turn([stream_of("cited_answer")])

    assert events[:4] == [
        TextDelta("Norris stopped once: "),
        TextDelta("he ran the hards from lap 17 to 53"),
        CitationDelta(STINT_SOURCE),
        TextDelta("."),
    ]
    end = events[4]
    assert isinstance(end, TurnEnd)
    assert (end.stop_reason, end.usage) == (
        StopReason.END_TURN,
        TokenUsage(
            input_tokens=96, cache_write_tokens=410, cache_read_tokens=1934, output_tokens=64
        ),
    )
    assert len(events) == 5


@pytest.mark.anyio
async def test_a_citation_of_anything_but_a_search_result_is_ignored() -> None:
    citation = {
        "type": "char_location",
        "cited_text": "x",
        "document_index": 0,
        "document_title": None,
        "start_char_index": 0,
        "end_char_index": 1,
    }
    reply = sse(
        message_start(),
        *text_block(0, "Hi."),
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "citations_delta", "citation": citation},
        },
        {"type": "content_block_stop", "index": 0},
        *stopped("end_turn"),
    )

    events, _ = await one_turn([reply])

    assert [event for event in events if not isinstance(event, TurnEnd)] == [TextDelta("Hi.")]


@pytest.mark.anyio
async def test_the_first_request_sends_the_model_the_prompt_the_tools_and_the_question() -> None:
    _, api = await one_turn([stream_of("tool_turn")])

    assert api.bodies == [
        {
            "model": "claude-opus-5-5",
            "max_tokens": 2048,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "medium"},
            "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": EPHEMERAL}],
            "tools": [
                {
                    "name": "driver_strategy",
                    "description": TOOL_DESCRIPTIONS[ToolName.DRIVER_STRATEGY],
                    "input_schema": {"type": "object", "title": "strategy"},
                },
                {
                    "name": "decline_question",
                    "description": TOOL_DESCRIPTIONS[ToolName.DECLINE_QUESTION],
                    "input_schema": {"type": "object", "title": "decline"},
                    "cache_control": EPHEMERAL,
                },
            ],
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "text", "text": QUESTION, "cache_control": EPHEMERAL}],
                }
            ],
            "stream": True,
        }
    ]


@pytest.mark.anyio
async def test_a_later_request_replays_the_turn_and_sends_each_result_as_its_kind() -> None:
    transcript: list[TranscriptEntry] = [
        Question(QUESTION),
        ModelTurn("Let me check his stints.", (), TOOL_TURN_RECORD),
        ToolReplies(
            (
                ToolReply("toolu_01", Found(STINTS_FOUND.blocks, omitted_rows=3)),
                ToolReply("toolu_02", Empty("No pit stops in this race.")),
                ToolReply("toolu_03", Rejected("driver_number: must be positive")),
                ToolReply("toolu_04", Failed()),
            )
        ),
    ]

    _, api = await one_turn([stream_of("cited_answer")], transcript)

    assert api.bodies[0]["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": QUESTION}]},
        {"role": "assistant", "content": list(TOOL_TURN_RECORD)},
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_01",
                    "content": [
                        search_result(STINT_SOURCE, "Norris, stint 2", "HARD, laps 17 to 53"),
                        search_result(
                            TRUNCATION_SOURCE,
                            "Result cut",
                            "3 more rows matched and are not shown. Narrow the call to see them.",
                        ),
                    ],
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_02",
                    "content": [{"type": "text", "text": "No pit stops in this race."}],
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_03",
                    "content": [
                        {"type": "text", "text": "Invalid input: driver_number: must be positive"}
                    ],
                    "is_error": True,
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_04",
                    "content": [{"type": "text", "text": FAILED_TOOL_MESSAGE}],
                    "is_error": True,
                    "cache_control": EPHEMERAL,
                },
            ],
        },
    ]


def search_result(source: str, title: str, text: str) -> dict[str, object]:
    return {
        "type": "search_result",
        "source": source,
        "title": title,
        "content": [{"type": "text", "text": text}],
        "citations": {"enabled": True},
    }


@pytest.mark.anyio
async def test_a_result_that_lost_no_rows_carries_no_notice() -> None:
    transcript: list[TranscriptEntry] = [
        Question(QUESTION),
        ModelTurn("", (), TOOL_TURN_RECORD),
        ToolReplies((ToolReply("toolu_01", STINTS_FOUND),)),
    ]

    _, api = await one_turn([stream_of("cited_answer")], transcript)

    replies = api.bodies[0]["messages"]
    assert isinstance(replies, list)
    assert [block["source"] for block in replies[-1]["content"][0]["content"]] == [STINT_SOURCE]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("max_tokens", StopReason.MAX_TOKENS),
        ("refusal", StopReason.REFUSAL),
        ("pause_turn", StopReason.PAUSE_TURN),
    ],
)
async def test_the_turn_ends_with_the_stop_reason_the_model_gave(
    reason: str, expected: StopReason
) -> None:
    events, _ = await one_turn([sse(message_start(), *text_block(0, "Hi"), *stopped(reason))])

    end = events[-1]
    assert isinstance(end, TurnEnd)
    assert end.stop_reason is expected


@pytest.mark.anyio
async def test_a_stream_that_ends_without_a_stop_reason_fails_the_turn() -> None:
    reply = sse(message_start(), *text_block(0, "Hi"), {"type": "message_stop"})

    with pytest.raises(RuntimeError, match="without a stop reason"):
        await one_turn([reply])


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reply",
    [
        error_reply(
            400, "invalid_request_error", "You have reached your specified API usage limits."
        ),
        error_reply(
            400,
            "invalid_request_error",
            "You have reached your specified workspace API usage limits.",
        ),
        error_reply(429, "rate_limit_error", "Spend limit", code="enforced_spend_limit_reached"),
    ],
    ids=["organization_limit", "workspace_limit", "tier_cap"],
)
async def test_the_providers_spend_limit_pauses_the_assistant(reply: Reply) -> None:
    with pytest.raises(SpendLimitReachedError):
        await one_turn([reply])


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reply",
    [
        error_reply(529, "overloaded_error", "Overloaded"),
        error_reply(500, "api_error", "Internal server error"),
        error_reply(429, "rate_limit_error", "Too many requests"),
        stream_of("overloaded_mid_stream"),
        httpx2.ConnectError("connection refused"),
    ],
    ids=["overloaded", "server_error", "rate_limited", "overloaded_mid_stream", "unreachable"],
)
async def test_a_model_that_cannot_answer_is_unavailable(reply: Reply) -> None:
    with pytest.raises(ModelUnavailableError):
        await one_turn([reply])


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reply",
    [
        error_reply(400, "invalid_request_error", "messages: tool_use ids must be unique"),
        error_reply(401, "authentication_error", "invalid x-api-key"),
    ],
    ids=["bad_request", "bad_key"],
)
async def test_any_other_error_fails_the_answer_as_itself(reply: Reply) -> None:
    with pytest.raises(anthropic.APIStatusError) as raised:
        await one_turn([reply])

    assert not isinstance(raised.value, SpendLimitReachedError | ModelUnavailableError)


@pytest.mark.anyio
async def test_a_tool_without_a_description_is_not_offered() -> None:
    weather = ToolSpec(ToolName.WEATHER, {"type": "object"})

    with pytest.raises(UndescribedToolError, match="weather"):
        await one_turn([stream_of("tool_turn")], specs=(weather,))


def test_the_tools_the_api_offers_today_are_all_described() -> None:
    offered = {
        ToolName.FIND_RACES,
        ToolName.RACE_RESULTS,
        ToolName.DRIVER_STRATEGY,
        ToolName.DECLINE_QUESTION,
    }

    assert set(TOOL_DESCRIPTIONS) == offered


def test_the_decline_offers_every_suggestion_by_its_id() -> None:
    description = TOOL_DESCRIPTIONS[ToolName.DECLINE_QUESTION]

    assert all(suggestion in description for suggestion in SuggestionId)
