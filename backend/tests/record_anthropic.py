"""Records the model's streams of one real answer into `fixtures/anthropic/` (phase 6, T4).

It calls the live API and spends a few cents: run it only when the author asks. It needs the
local stack with 2024 transformed and an `ANTHROPIC_API_KEY`; the other settings come from the
environment, as the API reads them. Only response bodies are written, never a request or its
headers, so the key cannot reach a fixture.

    cd backend && set -a && . ../.env && set +a && uv run python -m tests.record_anthropic
"""

import asyncio
import os
from pathlib import Path

import anthropic
import httpx2
from pydantic import SecretStr

from f1_strategy.adapters.assistant_suggestions import SUGGESTIONS, SuggestionId
from f1_strategy.adapters.assistant_tools import (
    DeclineQuestion,
    DriverStrategy,
    FindRaces,
    RaceResults,
)
from f1_strategy.adapters.clean_store import PostgresRaceFacts, connection_pool
from f1_strategy.adapters.http.services import SystemClock
from f1_strategy.adapters.language_model import ClaudeModel, ModelOptions
from f1_strategy.adapters.settings import ApiSettings
from f1_strategy.application.assistant import (
    AnswerLimits,
    AnswerMeter,
    AnswerQuestion,
    AnswerTools,
)
from f1_strategy.domain.assistant import AnswerEvent

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic"
RECORDING = "norris_monza_turn"
LOCAL_POSTGRES_PORT = 5435
RECORDER_POOL_SIZE = 2
SUGGESTION = SuggestionId.NORRIS_MONZA_STOPS
# The body is handed on already decoded, so these would make httpx2 decode it a second time.
BODY_ENCODING_HEADERS = frozenset({"content-encoding", "content-length", "transfer-encoding"})


class RecordingTransport(httpx2.AsyncBaseTransport):
    """Writes each response body to the next numbered fixture, then hands it on whole."""

    def __init__(self) -> None:
        self._inner = httpx2.AsyncHTTPTransport()
        self.written: list[Path] = []

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self._inner.handle_async_request(request)
        body = await response.aread()
        path = FIXTURES / f"{RECORDING}_{len(self.written) + 1}.sse"
        path.write_bytes(body)
        self.written.append(path)
        headers = {k: v for k, v in response.headers.items() if k not in BODY_ENCODING_HEADERS}
        return httpx2.Response(response.status_code, headers=headers, content=body)

    async def aclose(self) -> None:
        await self._inner.aclose()


def local_settings() -> ApiSettings:
    """The API's settings from the environment, with the stack's ports as seen from the host."""
    return ApiSettings(
        image_sha="local",
        postgres_uri=SecretStr(_local_postgres_uri()),
        redis_uri=SecretStr("redis://localhost:6379/0"),
        assistant_redis_uri=SecretStr("redis://localhost:6379/1"),
        assistant_enabled=True,
    )


def _local_postgres_uri() -> str:
    user, password, database = (
        os.environ["POSTGRES_USER"],
        os.environ["POSTGRES_PASSWORD"],
        os.environ["POSTGRES_DB"],
    )
    return f"postgresql://{user}:{password}@localhost:{LOCAL_POSTGRES_PORT}/{database}"


async def record() -> None:
    settings = local_settings()
    transport = RecordingTransport()
    client = anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key.get_secret_value(),
        max_retries=0,
        timeout=settings.assistant_model_timeout_s,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=transport),
    )
    model = ClaudeModel(
        client,
        ModelOptions(
            settings.assistant_model,
            settings.assistant_max_output_tokens,
            settings.assistant_model_effort,
        ),
    )
    pool = connection_pool(
        settings.postgres_uri.get_secret_value(),
        max_size=RECORDER_POOL_SIZE,
        connect_timeout_s=settings.postgres_connect_timeout_s,
    )
    question = next(s.question for s in SUGGESTIONS if s.suggestion_id is SUGGESTION)

    async def show(event: AnswerEvent) -> None:
        print(event)  # noqa: T201 - the recorder reports to the author's terminal

    async with pool:
        facts = PostgresRaceFacts(pool)
        rows = settings.assistant_tool_max_rows
        answer = AnswerQuestion(
            model,
            AnswerTools(
                (FindRaces(facts, rows), RaceResults(facts, rows), DriverStrategy(facts, rows)),
                DeclineQuestion(),
                facts,
            ),
            SystemClock(),
            AnswerLimits(settings.assistant_max_tool_rounds, settings.assistant_answer_timeout_s),
        )
        try:
            await answer(question, show, AnswerMeter())
        finally:
            await model.aclose()
    for path in transport.written:
        print(f"wrote {path.name}")  # noqa: T201 - the recorder reports to the author's terminal


if __name__ == "__main__":
    asyncio.run(record(), loop_factory=asyncio.SelectorEventLoop)
