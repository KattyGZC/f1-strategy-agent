import pytest
from pydantic import ValidationError

from f1_strategy.adapters.settings import ApiSettings, Settings
from tests.images import IMAGE_SHA

API_VALUES: dict[str, object] = {
    "image_sha": IMAGE_SHA,
    "log_level": "INFO",
    "readiness_timeout_s": 2,
    "postgres_uri": "postgresql://f1:f1@localhost:5432/f1",
    "postgres_connect_timeout_s": 5,
    "postgres_pool_size": 2,
    "redis_uri": "redis://localhost:6379/0",
    "assistant_redis_uri": "redis://localhost:6380/0",
    "redis_max_connections": 8,
    "redis_timeout_s": 5,
    "replay_max_active": 2,
    "replay_idle_ttl_s": 60,
    "replay_tick_s": 0.25,
    "replay_lease_s": 5,
    "replay_append_batch": 2,
    "assistant_enabled": False,
    "assistant_question_max_chars": 500,
    "anthropic_api_key": "",
    "assistant_model": "claude-opus-5-5",
    "assistant_model_effort": "medium",
    "assistant_max_output_tokens": 2048,
    "assistant_model_max_retries": 1,
    "assistant_model_timeout_s": 45,
    "assistant_answer_timeout_s": 60,
    "assistant_max_tool_rounds": 6,
    "assistant_tool_max_rows": 60,
    "assistant_max_concurrent": 4,
    "assistant_daily_budget_usd": 2,
    "assistant_monthly_budget_usd": 25,
    "assistant_answer_reserve_usd": "0.75",
    "assistant_price_input_per_mtok_usd": 4,
    "assistant_price_cache_write_per_mtok_usd": 5,
    "assistant_price_cache_read_per_mtok_usd": "0.20",
    "assistant_price_output_per_mtok_usd": 20,
    "voyage_api_key": "",
    "voyage_base_url": "https://voyage.test/v1",
    "voyage_requests_per_minute": 60,
    "voyage_backoff_base_s": 2,
    "embedding_model": "voyage-4",
    "embedding_dimension": 1024,
    "rules_query_timeout_s": 10,
    "rules_query_max_attempts": 2,
    "rules_top_k": 5,
    "rules_min_score": 0.4,
    "rules_excerpt_max_chars": 600,
}
KEYS = {"anthropic_api_key": "sk-test", "voyage_api_key": "pa-test"}


def api_settings(**overrides: object) -> ApiSettings:
    return ApiSettings.model_validate({**API_VALUES, **overrides})


def test_a_disabled_assistant_needs_no_key() -> None:
    assert api_settings().anthropic_api_key.get_secret_value() == ""


@pytest.mark.parametrize(
    ("missing", "name"),
    [("anthropic_api_key", "ANTHROPIC_API_KEY"), ("voyage_api_key", "VOYAGE_API_KEY")],
)
def test_an_enabled_assistant_needs_each_of_its_keys(missing: str, name: str) -> None:
    with pytest.raises(ValidationError, match=f"{name} is required when ASSISTANT_ENABLED"):
        api_settings(assistant_enabled=True, **{**KEYS, missing: ""})


def test_an_enabled_assistant_with_its_keys_is_valid() -> None:
    settings = api_settings(assistant_enabled=True, **KEYS)

    assert settings.anthropic_api_key.get_secret_value() == "sk-test"
    assert settings.voyage_api_key.get_secret_value() == "pa-test"


@pytest.mark.parametrize(
    ("setting", "name"),
    [
        ("assistant_model_timeout_s", "ASSISTANT_MODEL_TIMEOUT_S"),
        ("rules_query_timeout_s", "RULES_QUERY_TIMEOUT_S"),
    ],
)
@pytest.mark.parametrize("timeout_s", [60, 75])
def test_a_timeout_not_below_the_answers_is_refused(
    setting: str, name: str, timeout_s: float
) -> None:
    with pytest.raises(ValidationError, match=f"{name} must be below ASSISTANT_ANSWER_TIMEOUT_S"):
        api_settings(**{setting: timeout_s})


def test_an_api_without_its_image_sha_is_refused() -> None:
    with pytest.raises(ValidationError, match="image_sha"):
        api_settings(image_sha="")


def test_the_keys_never_show_in_the_settings_repr() -> None:
    settings = api_settings(
        assistant_enabled=True, anthropic_api_key="sk-secret", voyage_api_key="pa-secret"
    )

    assert "sk-secret" not in repr(settings)
    assert "pa-secret" not in repr(settings)


# Short, so the error's echo of its input could not cut them off.
SECRETS = {"postgres_uri": "pg-secret", "voyage_api_key": "pa-secret"}


@pytest.mark.parametrize(
    "values",
    [
        pytest.param(SECRETS, id="missing"),
        pytest.param({**API_VALUES, "voyage_api_key": ["pa-secret"]}, id="secret-of-wrong-type"),
    ],
)
def test_a_refused_api_setting_never_echoes_the_secrets(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError) as refused:
        ApiSettings.model_validate(values)

    assert "pg-secret" not in str(refused.value)
    assert "pa-secret" not in str(refused.value)


def test_a_refused_cli_setting_never_echoes_the_secrets() -> None:
    with pytest.raises(ValidationError) as refused:
        Settings.model_validate({**SECRETS, "mongo_uri": "mongo-secret"})

    assert "pg-secret" not in str(refused.value)
    assert "mongo-secret" not in str(refused.value)
