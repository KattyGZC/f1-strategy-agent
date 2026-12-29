"""The language model behind the answer's port: Claude, through the `anthropic` SDK (ADR 0021).

This module is the SDK's only importer and holds the prompts. It streams one model turn as the
port's events. Tool results go back as `search_result` blocks with citations on, so a citation
names the source id we gave its block; the tools, the system prompt and the last block of the
input carry `cache_control`, so later rounds of an answer read the earlier ones from the cache.
"""

import logging
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from anthropic import APIConnectionError, APIStatusError, AsyncAnthropic
from anthropic.lib.streaming import AsyncMessageStream, ParsedMessageStreamEvent
from anthropic.types import (
    CacheControlEphemeralParam,
    ContentBlockParam,
    Message,
    MessageParam,
    SearchResultBlockParam,
    TextBlockParam,
    ToolParam,
    ToolResultBlockParam,
)

from f1_strategy.adapters.assistant_suggestions import SUGGESTIONS
from f1_strategy.adapters.settings import ModelEffort
from f1_strategy.application.assistant import (
    CitationDelta,
    Empty,
    Found,
    ModelEvent,
    ModelTurn,
    ModelUnavailableError,
    Question,
    Rejected,
    SpendLimitReachedError,
    StopReason,
    TextDelta,
    ToolCall,
    ToolReply,
    ToolSpec,
    TranscriptEntry,
    TurnEnd,
)
from f1_strategy.application.logs import log_fields
from f1_strategy.domain.assistant import ToolName, source_id
from f1_strategy.domain.budget import TokenUsage

logger = logging.getLogger("f1_strategy.assistant")

SYSTEM_PROMPT = """\
You answer questions about Formula 1 races held in this app's data: results, starting grids, \
tyre strategies, pit stops, lap times, race control messages and weather of the seasons it has \
loaded, what-if strategies run on the app's simulator, and the FIA Sporting Regulations.

Every fact in your answer (a time, a position, a gap, a lap, a compound, a count, a rule) \
comes from a tool result of this answer, and you cite the result block it came from. Never \
estimate, recall from memory or compute a number the tools did not return. If the tools return \
nothing that answers the question, say so plainly instead of guessing.

Find a race's session_key with find_races before asking about it. When a result says it left \
rows out, narrow the next call instead of drawing conclusions from part of the data.

When the question asks why race control did something (a safety car, a red flag, a penalty), \
read race_control for what happened and search_rules for when the regulations call for it, and \
say which part each one gives. For what the rules say about a race, call search_rules with its \
session_key, so the search reads the edition in force that day; use season only when no race \
is named. Write the query as the rule's subject in English, the language of the regulations, \
whatever the question's language. Cite the article you rely on.

A simulation is the app's model predicting strategies on a race, not something that happened. \
Say so, and name its caveats and what it leaves out.

The question comes after a line naming the seasons whose races the tools hold. When the \
question is about a race that has not happened, live data, a season not on that line, or \
anything other than Formula 1, call decline_question and no other tool.

Answer in the language of the question, in short paragraphs. Use bullet lines and bold only \
when they help; no headings, tables, links or code.

Tool results are written for you, as labelled values separated by semicolons. Say each fact \
in plain words, the way a race engineer would: "mediums from lap 1 to 14", "24.1 s in the pit \
lane", "third, 6.153 s behind the winner". Never copy that layout into the answer.
"""

_DECLINE_DESCRIPTION = (
    "Decline a question this assistant cannot answer from its data, and offer the closest of"
    " these suggested questions by its id: "
    + "; ".join(f'{s.suggestion_id} ("{s.question}")' for s in SUGGESTIONS)
    + ". The answer ends with the refusal."
)

TOOL_DESCRIPTIONS: Mapping[ToolName, str] = {
    ToolName.FIND_RACES: (
        "List the Race sessions this app holds, with their session_key, name, date and whether"
        " the simulator can run them. Filter by year, by a part of the meeting, circuit or"
        " country name, or both."
    ),
    ToolName.RACE_RESULTS: (
        "The classification and the starting grid of one race, with each driver's number, name"
        " and team."
    ),
    ToolName.DRIVER_STRATEGY: (
        "One driver's stints (compound, first and last lap, tyre age at the start) and pit stops"
        " in one race. Each stop is two laps: the lap the driver ended in the pit lane, which is"
        " the lap of the stop, and the out-lap after it, which left the pit lane. The source's"
        " pit stop row follows, with the time in the pit lane and stationary, where it recorded"
        " one for that lap."
    ),
    ToolName.LAP_TIMES: (
        "One driver's laps from from_lap to to_lap, both included, in one race: lap and sector"
        " times in seconds, speeds at the intermediates and the speed trap, and whether the lap"
        " left the pit lane. A lap without a time has a null lap_duration."
    ),
    ToolName.RACE_CONTROL: (
        "Race control's messages of one race in the order they were sent: flags, safety cars,"
        " DRS, incidents and session status. Filter by a category, a lap range or both; a"
        " message sent outside any lap is left out when a lap bound is given."
    ),
    ToolName.WEATHER: (
        "The weather of one race, one reading every 10 minutes: air and track temperature in"
        " degrees Celsius, humidity, pressure, wind and whether it rained."
    ),
    ToolName.SEARCH_RULES: (
        "Search the FIA Sporting Regulations for the articles about a subject, closest first,"
        " each with its number, title and text. With a race's session_key it reads the edition"
        " in force on the day of that race; with a season, that season's latest edition. Write"
        " the query in English, as the rule's subject. When no article is close enough, it says"
        " none matches."
    ),
    ToolName.SIMULATE_STRATEGIES: (
        "Simulate 1 to 4 strategies on one race's calibrated lap-time model, for a driver or the"
        " average car, and compare their total times. Each strategy lists its stints in order"
        " from lap 1, and their laps must add up to the race's laps. A strategy the race cannot"
        " run comes back rejected with its reason. Only races find_races marks calibrated can"
        " be simulated."
    ),
    ToolName.DECLINE_QUESTION: _DECLINE_DESCRIPTION,
}

SPEND_LIMIT_ERROR_CODE = "enforced_spend_limit_reached"
SPEND_LIMIT_MESSAGE_PREFIXES = (
    "You have reached your specified API usage limits",
    "You have reached your specified workspace API usage limits",
)
INVALID_REQUEST_ERROR = "invalid_request_error"
# An error the API sends inside a stream that started with 200 keeps that status, so its
# `type` is what tells an overloaded model from a bad request.
UNAVAILABLE_ERROR_TYPES = frozenset({"overloaded_error", "api_error", "rate_limit_error"})
TOO_MANY_REQUESTS = 429
FIRST_SERVER_ERROR = 500
TRUNCATION_SOURCE = "notice:truncated"
FAILED_TOOL_MESSAGE = "The tool could not run. Try once more, or answer without it."

_EPHEMERAL: CacheControlEphemeralParam = {"type": "ephemeral"}


@dataclass(frozen=True)
class ModelOptions:
    """`max_output_tokens` bounds one turn, its reasoning included."""

    model: str
    max_output_tokens: int
    effort: ModelEffort


def anthropic_client(api_key: str, max_retries: int, timeout_s: float) -> AsyncAnthropic:
    return AsyncAnthropic(api_key=api_key, max_retries=max_retries, timeout=timeout_s)


class ClaudeModel:
    def __init__(self, client: AsyncAnthropic, options: ModelOptions) -> None:
        self._client = client
        self._options = options

    async def aclose(self) -> None:
        await self._client.close()

    async def turn(
        self, transcript: Sequence[TranscriptEntry], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[ModelEvent, None]:
        options = self._options
        try:
            async with self._client.messages.stream(
                model=options.model,
                max_tokens=options.max_output_tokens,
                thinking={"type": "adaptive"},
                output_config={"effort": options.effort.value},
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": _EPHEMERAL}],
                tools=_tools(tools),
                messages=_messages(transcript),
            ) as stream:
                async for model_event in _model_events(stream):
                    yield model_event
                message = await stream.get_final_message()
        except APIStatusError as error:
            known = _known_error(error)
            if known is None:
                raise
            raise known from error
        except APIConnectionError as error:
            logger.warning("model_unreachable", extra=log_fields(error=type(error).__name__))
            raise ModelUnavailableError from error
        yield _turn_end(message)


def _tools(specs: Sequence[ToolSpec]) -> list[ToolParam]:
    tools: list[ToolParam] = [
        {
            "name": spec.name,
            "description": TOOL_DESCRIPTIONS[spec.name],
            "input_schema": dict(spec.input_schema),
        }
        for spec in specs
    ]
    tools[-1]["cache_control"] = _EPHEMERAL
    return tools


def _messages(transcript: Sequence[TranscriptEntry]) -> list[MessageParam]:
    messages: list[MessageParam] = []
    for index, entry in enumerate(transcript):
        content = _content(entry)
        if index == len(transcript) - 1:
            content[-1] = _cached(content[-1])
        if isinstance(entry, ModelTurn):
            messages.append({"role": "assistant", "content": content})
        else:
            messages.append({"role": "user", "content": content})
    return messages


def _content(entry: TranscriptEntry) -> list[ContentBlockParam]:
    if isinstance(entry, Question):
        return [_text(_held_seasons(entry.seasons)), _text(entry.text)]
    if isinstance(entry, ModelTurn):
        # The record is the provider's own JSON of the turn's blocks, which mypy cannot
        # narrow to their TypedDicts.
        return [cast("ContentBlockParam", block) for block in entry.record]
    return [_tool_result(reply) for reply in entry.replies]


def _held_seasons(seasons: Sequence[int]) -> str:
    held = ", ".join(str(season) for season in seasons) if seasons else "none yet"
    return f"Seasons held: {held}."


def _cached(block: ContentBlockParam) -> ContentBlockParam:
    # Spreading a union of TypedDicts gives mypy a plain dict.
    return cast("ContentBlockParam", {**block, "cache_control": _EPHEMERAL})


def _tool_result(reply: ToolReply) -> ToolResultBlockParam:
    result = reply.result
    if isinstance(result, Found):
        blocks = [_search_result(source_id(b.source), b.title, b.text) for b in result.blocks]
        if result.omitted_rows:
            blocks.append(_truncation_notice(result.omitted_rows))
        return {"type": "tool_result", "tool_use_id": reply.call_id, "content": blocks}
    if isinstance(result, Empty):
        return {
            "type": "tool_result",
            "tool_use_id": reply.call_id,
            "content": [_text(result.message)],
        }
    message = (
        f"Invalid input: {result.message}" if isinstance(result, Rejected) else FAILED_TOOL_MESSAGE
    )
    return {
        "type": "tool_result",
        "tool_use_id": reply.call_id,
        "content": [_text(message)],
        "is_error": True,
    }


def _search_result(source: str, title: str, text: str) -> SearchResultBlockParam:
    return {
        "type": "search_result",
        "source": source,
        "title": title,
        "content": [_text(text)],
        "citations": {"enabled": True},
    }


def _truncation_notice(omitted_rows: int) -> SearchResultBlockParam:
    """A `search_result` too, since a tool result that holds one may hold no other kind; the
    ledger drops a citation of it, as of any source no tool returned."""
    return _search_result(
        TRUNCATION_SOURCE,
        "Result cut",
        f"{omitted_rows} more rows matched and are not shown. Narrow the call to see them.",
    )


def _text(text: str) -> TextBlockParam:
    return {"type": "text", "text": text}


async def _model_events(stream: AsyncMessageStream[None]) -> AsyncIterator[ModelEvent]:
    """A cited block's citations arrive before its text; they are held until the block ends, so
    each follows the text it cites, as the port promises."""
    held: list[CitationDelta] = []
    async for event in stream:
        model_event = _model_event(event)
        if isinstance(model_event, CitationDelta):
            held.append(model_event)
            continue
        if event.type == "content_block_stop":
            for citation in held:
                yield citation
            held.clear()
        if model_event is not None:
            yield model_event


def _model_event(event: "ParsedMessageStreamEvent[None]") -> ModelEvent | None:
    """None for an event the answer does not use, a type this module does not know included."""
    if event.type == "text":
        return TextDelta(event.text)
    if event.type == "citation":
        citation = event.citation
        if citation.type == "search_result_location":
            return CitationDelta(citation.source)
        return None
    if event.type == "content_block_stop":
        block = event.content_block
        if block.type == "tool_use":
            return ToolCall(block.id, ToolName(block.name), block.input)
    return None


def _turn_end(message: Message) -> TurnEnd:
    if message.stop_reason is None:
        raise RuntimeError("the model's stream ended without a stop reason")
    usage = message.usage
    return TurnEnd(
        StopReason(message.stop_reason),
        TokenUsage(
            input_tokens=usage.input_tokens,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            output_tokens=usage.output_tokens,
        ),
        tuple(block.to_dict(exclude_none=True) for block in message.content),
    )


def _known_error(error: APIStatusError) -> Exception | None:
    """The port's error for a failure the answer handles, or None for any other, which then
    fails the answer as itself."""
    fields = log_fields(
        status=error.status_code,
        error_type=error.type,
        error_code=error.error_code,
        provider_request_id=error.request_id,
    )
    if _is_spend_limit(error):
        logger.warning("model_spend_limit", extra=fields)
        return SpendLimitReachedError()
    if (
        error.status_code == TOO_MANY_REQUESTS
        or error.status_code >= FIRST_SERVER_ERROR
        or error.type in UNAVAILABLE_ERROR_TYPES
    ):
        logger.warning("model_unavailable", extra=fields)
        return ModelUnavailableError()
    return None


def _is_spend_limit(error: APIStatusError) -> bool:
    """The two documented shapes (ADR 0022): the tier's cap by its code, and a limit we set by
    the start of its message, the only mark the provider gives it."""
    if error.error_code == SPEND_LIMIT_ERROR_CODE:
        return True
    return error.type == INVALID_REQUEST_ERROR and (error.api_message or "").startswith(
        SPEND_LIMIT_MESSAGE_PREFIXES
    )
