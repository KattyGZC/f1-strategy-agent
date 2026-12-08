from enum import StrEnum
from typing import Self

from pydantic import Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings

from f1_strategy.adapters.embeddings import MAX_TEXTS_PER_REQUEST
from f1_strategy.adapters.observability import LogLevel


class ModelEffort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class PostgresSettings(BaseSettings):
    postgres_uri: SecretStr
    postgres_connect_timeout_s: int = Field(gt=0)


class Settings(PostgresSettings):
    mongo_uri: SecretStr
    mongo_database: str = Field(min_length=1)
    openf1_base_url: HttpUrl
    openf1_requests_per_second: int = Field(gt=0)
    openf1_requests_per_minute: int = Field(gt=0)
    openf1_max_concurrency: int = Field(gt=0)
    openf1_max_attempts: int = Field(gt=0)
    openf1_backoff_base_s: float = Field(gt=0)
    openf1_timeout_s: float = Field(gt=0)
    fia_max_attempts: int = Field(gt=0)
    fia_backoff_base_s: float = Field(gt=0)
    fia_timeout_s: float = Field(gt=0)
    session_settle_h: int = Field(ge=0)
    telemetry_window_min: int = Field(gt=0)
    transform_max_concurrency: int = Field(gt=0)
    transform_max_attempts: int = Field(gt=0)
    transform_backoff_base_s: float = Field(gt=0)
    voyage_api_key: SecretStr
    voyage_base_url: HttpUrl
    voyage_requests_per_minute: int = Field(gt=0)
    voyage_max_attempts: int = Field(gt=0)
    voyage_backoff_base_s: float = Field(gt=0)
    voyage_timeout_s: float = Field(gt=0)
    embedding_model: str = Field(min_length=1)
    embedding_dimension: int = Field(gt=0)
    embedding_batch_size: int = Field(gt=0, le=MAX_TEXTS_PER_REQUEST)


class ApiSettings(PostgresSettings):
    log_level: LogLevel
    readiness_timeout_s: float = Field(gt=0)
    postgres_pool_size: int = Field(gt=0)
    redis_uri: SecretStr
    redis_max_connections: int = Field(gt=0)
    redis_timeout_s: float = Field(gt=0)
    replay_max_active: int = Field(gt=0)
    replay_idle_ttl_s: int = Field(gt=0)
    replay_tick_s: float = Field(gt=0)
    replay_lease_s: float = Field(gt=0)
    replay_append_batch: int = Field(gt=0)
    assistant_enabled: bool
    assistant_question_max_chars: int = Field(gt=0)
    anthropic_api_key: SecretStr
    assistant_model: str = Field(min_length=1)
    assistant_model_effort: ModelEffort
    assistant_max_output_tokens: int = Field(gt=0)
    assistant_model_max_retries: int = Field(ge=0)
    assistant_model_timeout_s: float = Field(gt=0)
    assistant_answer_timeout_s: float = Field(gt=0)
    assistant_max_tool_rounds: int = Field(gt=0)
    assistant_tool_max_rows: int = Field(gt=0)

    @model_validator(mode="after")
    def _assistant_can_run(self) -> Self:
        """A model call that outlives the answer would end it as a timeout instead of with the
        model's own code (ADR 0021); the key is required only by an enabled assistant."""
        if self.assistant_model_timeout_s >= self.assistant_answer_timeout_s:
            raise ValueError("ASSISTANT_MODEL_TIMEOUT_S must be below ASSISTANT_ANSWER_TIMEOUT_S")
        if self.assistant_enabled and not self.anthropic_api_key.get_secret_value():
            raise ValueError("ANTHROPIC_API_KEY is required when ASSISTANT_ENABLED is true")
        return self
