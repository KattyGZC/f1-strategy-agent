"""The use cases the API serves, built once per process from the settings."""

import asyncio
import os
import secrets
import socket
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from f1_strategy.adapters.assistant_tools import (
    DeclineQuestion,
    DriverStrategy,
    FindRaces,
    LapTimes,
    RaceControlMessages,
    RaceResults,
    RaceWeather,
    RulesSearch,
    SearchRules,
    SimulateStrategiesTool,
)
from f1_strategy.adapters.clean_store import (
    Pool,
    PostgresCalibratedRaces,
    PostgresPing,
    PostgresRaceFacts,
    PostgresReplayRows,
    PostgresSessionCatalog,
    connection_pool,
)
from f1_strategy.adapters.embeddings import VoyageEmbedder
from f1_strategy.adapters.http_client import HttpClient, http_client
from f1_strategy.adapters.language_model import ClaudeModel, ModelOptions, anthropic_client
from f1_strategy.adapters.rate_limit import per_minute
from f1_strategy.adapters.replay_store import RedisPing, RedisReplayStore, redis_client
from f1_strategy.adapters.rule_store import PostgresRuleIndex
from f1_strategy.adapters.rules_manifest import RULES_MANIFEST, load_rules_manifest
from f1_strategy.adapters.settings import ApiSettings
from f1_strategy.application.assistant import AnswerLimits, AnswerQuestion
from f1_strategy.application.embedding import EmbeddingModel
from f1_strategy.application.readiness import CheckReadiness, Dependency
from f1_strategy.application.replay import (
    ControlReplay,
    ProduceReplay,
    ReplayPolicy,
    ReplayProducers,
    SeekReplay,
    StartReplay,
    WatchReplay,
)
from f1_strategy.application.sessions import ListSessions, ReadSession
from f1_strategy.application.simulation import ListRaces, ReadRace, SimulateStrategies
from f1_strategy.domain.retry import RetryPolicy
from f1_strategy.domain.rules import RuleEdition

REPLAY_ID_BYTES = 16


class AssistantDisabledError(Exception):
    def __init__(self) -> None:
        super().__init__("the assistant is turned off on this server")


@dataclass(frozen=True)
class AssistantAvailable:
    answer: AnswerQuestion
    question_max_chars: int


@dataclass(frozen=True)
class AssistantDisabled:
    pass


type Assistant = AssistantAvailable | AssistantDisabled


@dataclass(frozen=True)
class ApiServices:
    start: StartReplay
    control: ControlReplay
    seek: SeekReplay
    watch: WatchReplay
    list_sessions: ListSessions
    read_session: ReadSession
    list_races: ListRaces
    read_race: ReadRace
    simulate: SimulateStrategies
    assistant: Assistant
    readiness: CheckReadiness


def running_services(request: Request) -> ApiServices:
    services = getattr(request.app.state, "services", None)
    if not isinstance(services, ApiServices):
        raise RuntimeError("the API services are not running; start the app with its lifespan")  # noqa: TRY004 - a missing lifespan, not a bad argument
    return services


Services = Annotated[ApiServices, Depends(running_services)]


class SystemClock:
    def __call__(self) -> float:
        return time.time()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def new_replay_id() -> str:
    """Unguessable: whoever knows a replay's id can control it."""
    return secrets.token_urlsafe(REPLAY_ID_BYTES)


def process_owner() -> str:
    """Names this process in the producer leases it holds."""
    return f"{socket.gethostname()}-{os.getpid()}"


@asynccontextmanager
async def api_services(settings: ApiSettings) -> AsyncIterator[ApiServices]:
    """The services, open for the block; leaving it stops this process's producers first."""
    pool = connection_pool(
        settings.postgres_uri.get_secret_value(),
        max_size=settings.postgres_pool_size,
        connect_timeout_s=settings.postgres_connect_timeout_s,
    )
    redis = redis_client(
        settings.redis_uri.get_secret_value(),
        settings.redis_max_connections,
        settings.redis_timeout_s,
    )
    clock = SystemClock()
    policy = ReplayPolicy(
        tick_s=settings.replay_tick_s,
        lease_s=settings.replay_lease_s,
        append_batch=settings.replay_append_batch,
    )
    rows = PostgresReplayRows(pool)
    catalog = PostgresSessionCatalog(pool)
    races = PostgresCalibratedRaces(pool)
    store = RedisReplayStore(redis, settings.replay_max_active, settings.replay_idle_ttl_s)
    producers = ReplayProducers(
        ProduceReplay(rows, store, policy, clock, owner=process_owner()), store
    )
    try:
        async with pool, assistant_service(settings, pool, clock) as assistant:
            try:
                yield ApiServices(
                    start=StartReplay(rows, store, producers, clock, new_replay_id),
                    control=ControlReplay(store, clock),
                    seek=SeekReplay(rows, store, producers, clock),
                    watch=WatchReplay(store, producers, policy),
                    list_sessions=ListSessions(catalog),
                    read_session=ReadSession(catalog),
                    list_races=ListRaces(races),
                    read_race=ReadRace(races),
                    simulate=SimulateStrategies(races),
                    assistant=assistant,
                    readiness=CheckReadiness(
                        {
                            Dependency.POSTGRES: PostgresPing(pool),
                            Dependency.REDIS: RedisPing(redis),
                        },
                        settings.readiness_timeout_s,
                    ),
                )
            finally:
                await producers.aclose()
    finally:
        await redis.aclose()


@asynccontextmanager
async def assistant_service(
    settings: ApiSettings, pool: Pool, clock: SystemClock
) -> AsyncIterator[Assistant]:
    """The assistant with its tools when it is enabled; leaving the block closes its model
    and embedding clients."""
    if not settings.assistant_enabled:
        yield AssistantDisabled()
        return
    client = anthropic_client(
        settings.anthropic_api_key.get_secret_value(),
        settings.assistant_model_max_retries,
        settings.assistant_model_timeout_s,
    )
    model = ClaudeModel(
        client,
        ModelOptions(
            settings.assistant_model,
            settings.assistant_max_output_tokens,
            settings.assistant_model_effort,
        ),
    )
    facts = PostgresRaceFacts(pool)
    max_rows = settings.assistant_tool_max_rows
    manifest = await asyncio.to_thread(load_rules_manifest, RULES_MANIFEST)
    voyage = http_client(
        settings.rules_query_timeout_s,
        None,
        str(settings.voyage_base_url),
        headers={"Authorization": f"Bearer {settings.voyage_api_key.get_secret_value()}"},
    )
    tools = (
        FindRaces(facts, max_rows),
        RaceResults(facts, max_rows),
        DriverStrategy(facts, max_rows),
        LapTimes(facts, max_rows),
        RaceControlMessages(facts, max_rows),
        RaceWeather(facts),
        SimulateStrategiesTool(facts, SimulateStrategies(PostgresCalibratedRaces(pool))),
    )
    limits = AnswerLimits(settings.assistant_max_tool_rounds, settings.assistant_answer_timeout_s)
    try:
        async with voyage as http:
            search = _search_rules(settings, facts, PostgresRuleIndex(pool), http, manifest)
            yield AssistantAvailable(
                AnswerQuestion(model, (*tools, search), DeclineQuestion(), clock, limits),
                settings.assistant_question_max_chars,
            )
    finally:
        await model.aclose()


def _search_rules(
    settings: ApiSettings,
    facts: PostgresRaceFacts,
    index: PostgresRuleIndex,
    http: HttpClient,
    manifest: Sequence[RuleEdition],
) -> SearchRules:
    model = EmbeddingModel(settings.embedding_model, settings.embedding_dimension)
    embedder = VoyageEmbedder(
        http,
        per_minute(settings.voyage_requests_per_minute),
        RetryPolicy(settings.rules_query_max_attempts, settings.voyage_backoff_base_s),
        model,
    )
    search = RulesSearch(
        model, settings.rules_top_k, settings.rules_min_score, settings.rules_excerpt_max_chars
    )
    return SearchRules(facts, index, embedder, manifest, search)
