"""The use cases the API serves, built once per process from the settings."""

import asyncio
import os
import secrets
import socket
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr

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
from f1_strategy.adapters.budget_store import BudgetLimits, RedisBudgetLedger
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
from f1_strategy.adapters.replay_store import (
    RedisClient,
    RedisPing,
    RedisReplayStore,
    redis_client,
)
from f1_strategy.adapters.rule_store import PostgresRuleIndex
from f1_strategy.adapters.rules_manifest import RULES_MANIFEST, load_rules_manifest
from f1_strategy.adapters.settings import ApiSettings
from f1_strategy.application.assistant import AnswerLimits, AnswerQuestion, AnswerTools
from f1_strategy.application.budget import BudgetedAnswers, BudgetPolicy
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
from f1_strategy.domain.budget import TokenPrices, micro_usd
from f1_strategy.domain.retry import RetryPolicy
from f1_strategy.domain.rules import RuleEdition

REPLAY_ID_BYTES = 16
ANSWER_ID_BYTES = 16
# An answer's place outlives its time limit by this much, so the place of a live answer that is
# settling is never given away; a process that died frees it after the sum.
ANSWER_PLACE_MARGIN_S = 15


class AssistantDisabledError(Exception):
    def __init__(self) -> None:
        super().__init__("the assistant is turned off on this server")


@dataclass(frozen=True)
class AssistantAvailable:
    answers: BudgetedAnswers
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

    def utc_now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic_s(self) -> float:
        return time.monotonic()


def new_replay_id() -> str:
    """Unguessable: whoever knows a replay's id can control it."""
    return secrets.token_urlsafe(REPLAY_ID_BYTES)


def new_answer_id() -> str:
    return secrets.token_urlsafe(ANSWER_ID_BYTES)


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
    redis = _redis(settings, settings.redis_uri)
    assistant_redis = _redis(settings, settings.assistant_redis_uri)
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
        async with pool, assistant_service(settings, pool, assistant_redis, clock) as assistant:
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
                            Dependency.ASSISTANT_REDIS: RedisPing(assistant_redis),
                        },
                        settings.readiness_timeout_s,
                    ),
                )
            finally:
                await producers.aclose()
    finally:
        await redis.aclose()
        await assistant_redis.aclose()


@asynccontextmanager
async def assistant_service(
    settings: ApiSettings, pool: Pool, redis: RedisClient, clock: SystemClock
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
            answer = AnswerQuestion(
                model, AnswerTools((*tools, search), DeclineQuestion(), facts), clock, limits
            )
            yield AssistantAvailable(
                BudgetedAnswers(
                    answer, _budget_ledger(settings, redis), clock, _budget(settings), new_answer_id
                ),
                settings.assistant_question_max_chars,
            )
    finally:
        await model.aclose()


def _redis(settings: ApiSettings, uri: SecretStr) -> RedisClient:
    return redis_client(
        uri.get_secret_value(), settings.redis_max_connections, settings.redis_timeout_s
    )


def _budget_ledger(settings: ApiSettings, redis: RedisClient) -> RedisBudgetLedger:
    limits = BudgetLimits(
        daily_micro_usd=micro_usd(settings.assistant_daily_budget_usd),
        monthly_micro_usd=micro_usd(settings.assistant_monthly_budget_usd),
        max_running=settings.assistant_max_concurrent,
        place_s=settings.assistant_answer_timeout_s + ANSWER_PLACE_MARGIN_S,
    )
    return RedisBudgetLedger(redis, limits)


def _budget(settings: ApiSettings) -> BudgetPolicy:
    prices = TokenPrices(
        settings.assistant_price_input_per_mtok_usd,
        settings.assistant_price_cache_write_per_mtok_usd,
        settings.assistant_price_cache_read_per_mtok_usd,
        settings.assistant_price_output_per_mtok_usd,
    )
    return BudgetPolicy(micro_usd(settings.assistant_answer_reserve_usd), prices)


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
