import json

import pytest
from pydantic import BaseModel

from f1_strategy.adapters.http import app
from f1_strategy.adapters.http.openapi import render_openapi
from f1_strategy.domain.assistant import AnswerEventKind
from f1_strategy.domain.replay import EventKind
from tests.images import IMAGE_SHA


def test_openapi_documents_the_health_response() -> None:
    document = json.loads(render_openapi())

    assert document["components"]["schemas"]["HealthResponse"] == {
        "properties": {
            "image_sha": {"title": "Image Sha", "type": "string"},
            "status": {"const": "ok", "title": "Status", "type": "string"},
        },
        "required": ["status", "image_sha"],
        "title": "HealthResponse",
        "type": "object",
    }
    assert set(document["paths"]) == {
        "/api/health",
        "/api/health/ready",
        "/api/replays",
        "/api/replays/{replay_id}",
        "/api/replays/{replay_id}/pause",
        "/api/replays/{replay_id}/resume",
        "/api/replays/{replay_id}/speed",
        "/api/replays/{replay_id}/seek",
        "/api/replays/{replay_id}/events",
        "/api/sessions",
        "/api/sessions/{session_key}",
        "/api/races",
        "/api/races/{session_key}",
        "/api/simulations",
        "/api/assistant",
        "/api/answers",
    }


def test_openapi_documents_every_replayed_event_the_failure_and_the_reset() -> None:
    document = json.loads(render_openapi())

    stream = document["paths"]["/api/replays/{replay_id}/events"]["get"]["responses"]
    data = stream["200"]["content"]["text/event-stream"]["itemSchema"]["properties"]["data"]
    refs = {ref["$ref"].rsplit("/", 1)[1] for ref in data["contentSchema"]["anyOf"]}
    union = document["components"]["schemas"]["ReplayEvent"]
    kinds = {
        document["components"]["schemas"][ref.rsplit("/", 1)[1]]["properties"]["kind"]["const"]
        for ref in union["discriminator"]["mapping"].values()
    }
    assert {"ReplayEvent", "ReplayFailedEvent", "ReplayResetEvent"} <= refs
    assert kinds == {kind.value for kind in EventKind}
    assert stream["404"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}
    }


def test_openapi_documents_every_answer_event_and_the_errors_before_the_stream() -> None:
    document = json.loads(render_openapi())

    answers = document["paths"]["/api/answers"]["post"]["responses"]
    data = answers["200"]["content"]["text/event-stream"]["itemSchema"]["properties"]["data"]
    refs = {ref["$ref"].rsplit("/", 1)[1] for ref in data["contentSchema"]["anyOf"]}
    union = document["components"]["schemas"]["AnswerEventBody"]
    kinds = {
        document["components"]["schemas"][ref.rsplit("/", 1)[1]]["properties"]["kind"]["const"]
        for ref in union["discriminator"]["mapping"].values()
    }
    assert "AnswerEventBody" in refs
    assert kinds == {kind.value for kind in AnswerEventKind}
    assert answers["422"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/InvalidRequestResponse"}}
    }
    assert answers["503"]["content"] == {
        "application/json": {
            "schema": {
                "anyOf": [
                    {"$ref": "#/components/schemas/AssistantPausedResponse"},
                    {"$ref": "#/components/schemas/ErrorResponse"},
                ]
            }
        }
    }
    paused = document["components"]["schemas"]["AssistantPausedResponse"]
    assert paused["required"] == ["detail", "code", "request_id", "resumes_at"]
    assert paused["properties"]["code"] == {"$ref": "#/components/schemas/ErrorCode"}


def test_openapi_rendering_is_stable() -> None:
    assert render_openapi() == render_openapi()


def test_a_registered_schema_that_conflicts_with_a_routes_fails_the_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ErrorResponse(BaseModel):
        reason: int

    monkeypatch.setattr(app, "EXTRA_SCHEMAS", (ErrorResponse,))

    with pytest.raises(RuntimeError, match="already holds another ErrorResponse"):
        app.create_app(image_sha=IMAGE_SHA).openapi()
