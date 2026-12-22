from fastapi.testclient import TestClient

from f1_strategy.adapters.http.app import create_app
from tests.images import IMAGE_SHA


def test_health_names_the_image_it_runs_in() -> None:
    response = TestClient(create_app(image_sha=IMAGE_SHA)).get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "image_sha": IMAGE_SHA}


def test_health_is_not_served_outside_the_api_prefix() -> None:
    response = TestClient(create_app(image_sha=IMAGE_SHA)).get("/health")

    assert response.status_code == 404
