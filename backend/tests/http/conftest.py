"""The API over a real PostgreSQL and Redis, holding the first minute of a sampled race."""

import asyncio
from collections.abc import Iterator
from contextlib import AbstractAsyncContextManager
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from f1_strategy.adapters.http.app import create_app
from f1_strategy.adapters.http.services import ApiServices, api_services
from f1_strategy.adapters.migrate import upgrade
from f1_strategy.adapters.settings import ApiSettings
from tests.http.api import SHORT_RACE, assistant_database, calibrate, flush, load
from tests.images import IMAGE_SHA
from tests.postgres import CONNECT_TIMEOUT_S, fresh_database


@pytest.fixture
def settings(postgres_server_uri: str, redis_server_uri: str) -> ApiSettings:
    postgres_uri = fresh_database(postgres_server_uri)
    upgrade(postgres_uri, CONNECT_TIMEOUT_S)
    asyncio.run(load(postgres_uri, SHORT_RACE), loop_factory=asyncio.SelectorEventLoop)
    asyncio.run(flush(redis_server_uri))
    return ApiSettings(
        image_sha=IMAGE_SHA,
        log_level="INFO",
        readiness_timeout_s=2,
        postgres_uri=SecretStr(postgres_uri),
        postgres_connect_timeout_s=CONNECT_TIMEOUT_S,
        postgres_pool_size=2,
        redis_uri=SecretStr(redis_server_uri),
        assistant_redis_uri=SecretStr(assistant_database(redis_server_uri)),
        redis_max_connections=8,
        redis_timeout_s=5,
        replay_max_active=2,
        replay_idle_ttl_s=60,
        replay_tick_s=0.02,
        replay_lease_s=1,
        replay_append_batch=2,
        assistant_enabled=False,
        assistant_question_max_chars=500,
        anthropic_api_key=SecretStr(""),
        assistant_model="claude-opus-5-5",
        assistant_model_effort="medium",
        assistant_max_output_tokens=2048,
        assistant_model_max_retries=1,
        assistant_model_timeout_s=45,
        assistant_answer_timeout_s=60,
        assistant_max_tool_rounds=6,
        assistant_tool_max_rows=60,
        assistant_max_concurrent=4,
        assistant_daily_budget_usd=Decimal(2),
        assistant_monthly_budget_usd=Decimal(25),
        assistant_answer_reserve_usd=Decimal("0.75"),
        assistant_price_input_per_mtok_usd=Decimal(4),
        assistant_price_cache_write_per_mtok_usd=Decimal(5),
        assistant_price_cache_read_per_mtok_usd=Decimal("0.20"),
        assistant_price_output_per_mtok_usd=Decimal(20),
        voyage_api_key=SecretStr(""),
        voyage_base_url="https://voyage.test/v1",
        voyage_requests_per_minute=60,
        voyage_backoff_base_s=2,
        embedding_model="voyage-4",
        embedding_dimension=1024,
        rules_query_timeout_s=10,
        rules_query_max_attempts=2,
        rules_top_k=5,
        rules_min_score=0.4,
        rules_excerpt_max_chars=600,
    )


@pytest.fixture
def client(settings: ApiSettings) -> Iterator[TestClient]:
    def services() -> AbstractAsyncContextManager[ApiServices]:
        return api_services(settings)

    # psycopg's async driver needs the selector loop, also in the test client's thread.
    options = {"loop_factory": asyncio.SelectorEventLoop}
    with TestClient(
        create_app(services, image_sha=IMAGE_SHA), backend_options=options
    ) as test_client:
        yield test_client


@pytest.fixture
def calibrated(settings: ApiSettings) -> None:
    """The race of the sample calibrated on the ten-lap model of the strategy tests."""
    postgres_uri = settings.postgres_uri.get_secret_value()
    asyncio.run(calibrate(postgres_uri), loop_factory=asyncio.SelectorEventLoop)
