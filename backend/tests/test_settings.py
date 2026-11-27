import pytest
from pydantic import ValidationError

from f1_strategy.adapters.settings import ApiSettings

API_VALUES: dict[str, object] = {
    "log_level": "INFO",
    "readiness_timeout_s": 2,
    "postgres_uri": "postgresql://f1:f1@localhost:5432/f1",
    "postgres_connect_timeout_s": 5,
    "postgres_pool_size": 2,
    "redis_uri": "redis://localhost:6379/0",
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
}


def api_settings(**overrides: object) -> ApiSettings:
    return ApiSettings.model_validate({**API_VALUES, **overrides})


def test_a_disabled_assistant_needs_no_key() -> None:
    assert api_settings().anthropic_api_key.get_secret_value() == ""


def test_an_enabled_assistant_needs_its_key() -> None:
    with pytest.raises(ValidationError, match="ANTHROPIC_API_KEY is required"):
        api_settings(assistant_enabled=True)


def test_an_enabled_assistant_with_its_key_is_valid() -> None:
    settings = api_settings(assistant_enabled=True, anthropic_api_key="sk-test")

    assert settings.anthropic_api_key.get_secret_value() == "sk-test"


@pytest.mark.parametrize("model_timeout_s", [60, 75])
def test_a_model_timeout_not_below_the_answers_is_refused(model_timeout_s: float) -> None:
    with pytest.raises(ValidationError, match="ASSISTANT_MODEL_TIMEOUT_S must be below"):
        api_settings(assistant_model_timeout_s=model_timeout_s)


def test_the_key_never_shows_in_the_settings_repr() -> None:
    settings = api_settings(assistant_enabled=True, anthropic_api_key="sk-secret")

    assert "sk-secret" not in repr(settings)
