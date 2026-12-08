import json
import math
from collections.abc import Callable
from pathlib import Path

import httpx2
import pytest

from f1_strategy.adapters.embeddings import VoyageEmbedder, VoyageError
from f1_strategy.adapters.rate_limit import RateLimit, SlidingWindowRateLimiter
from f1_strategy.application.embedding import EmbeddingModel, Vector
from f1_strategy.domain.retry import RetryPolicy
from tests.record_voyage import DOCUMENTS, UNKNOWN_MODEL

FIXTURES = Path(__file__).parent / "fixtures" / "voyage"
MODEL = EmbeddingModel("voyage-4", 1024)
RETRY = RetryPolicy(max_attempts=3, backoff_base_s=0.5)

type Reply = Callable[[], httpx2.Response]


def recorded(name: str) -> dict[str, object]:
    body: dict[str, object] = json.loads((FIXTURES / f"{name}.json").read_bytes())
    return body


def answer(body: object, status: int = 200) -> Reply:
    return lambda: httpx2.Response(status, json=body)


TWO_DOCUMENTS = recorded("two_documents")


class Voyage:
    def __init__(self, *replies: Reply) -> None:
        self._replies = list(replies)
        self.requests: list[httpx2.Request] = []
        self.sleeps: list[float] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._replies.pop(0)()

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    async def embed(self, texts: tuple[str, ...] = DOCUMENTS) -> tuple[Vector, ...]:
        async with httpx2.AsyncClient(
            base_url="https://voyage.test/v1", transport=httpx2.MockTransport(self)
        ) as http:
            limiter = SlidingWindowRateLimiter([RateLimit(1000, 60)])
            embedder = VoyageEmbedder(http, limiter, RETRY, MODEL, sleep=self.sleep)
            return await embedder.embed_documents(texts)


def recorded_data() -> list[dict[str, object]]:
    data = TWO_DOCUMENTS["data"]
    assert isinstance(data, list)
    return data


def recorded_vectors() -> list[object]:
    ordered = sorted(recorded_data(), key=lambda item: str(item["index"]))
    return [item["embedding"] for item in ordered]


@pytest.mark.anyio
async def test_the_documents_are_posted_as_the_reference_documents_them() -> None:
    voyage = Voyage(answer(TWO_DOCUMENTS))

    await voyage.embed()

    (request,) = voyage.requests
    assert (request.method, str(request.url)) == ("POST", "https://voyage.test/v1/embeddings")
    assert json.loads(request.content) == {
        "input": list(DOCUMENTS),
        "model": "voyage-4",
        "input_type": "document",
        "output_dimension": 1024,
        "truncation": False,
    }


@pytest.mark.anyio
async def test_the_recorded_answer_gives_one_unit_vector_per_text_in_order() -> None:
    vectors = await Voyage(answer(TWO_DOCUMENTS)).embed()

    assert [list(vector) for vector in vectors] == recorded_vectors()
    assert [len(vector) for vector in vectors] == [1024, 1024]
    for vector in vectors:
        assert math.sqrt(math.fsum(value * value for value in vector)) == pytest.approx(1, abs=1e-3)


@pytest.mark.anyio
async def test_vectors_follow_their_index_not_their_position_in_the_answer() -> None:
    reversed_body = {**TWO_DOCUMENTS, "data": recorded_data()[::-1]}

    vectors = await Voyage(answer(reversed_body)).embed()

    assert [list(vector) for vector in vectors] == recorded_vectors()


@pytest.mark.parametrize("status", [429, 500, 503])
@pytest.mark.anyio
async def test_a_rate_limit_or_a_server_error_is_retried_with_backoff(status: int) -> None:
    voyage = Voyage(answer({"detail": "busy"}, status), answer(TWO_DOCUMENTS))

    vectors = await voyage.embed()

    assert len(vectors) == 2
    assert (len(voyage.requests), voyage.sleeps) == (2, [0.5])


@pytest.mark.anyio
async def test_retries_stop_at_the_attempt_limit() -> None:
    voyage = Voyage(*(answer({"detail": "busy"}, 503) for _ in range(3)))

    with pytest.raises(VoyageError, match=r'^POST /embeddings -> 503 \{"detail":"busy"\}$'):
        await voyage.embed()

    assert (len(voyage.requests), voyage.sleeps) == (3, [0.5, 1.0])


@pytest.mark.anyio
async def test_a_refused_request_fails_at_once_with_the_start_of_voyage_s_reason() -> None:
    refusal = (FIXTURES / "unknown_model.json").read_text(encoding="utf-8")
    voyage = Voyage(lambda: httpx2.Response(400, text=refusal))

    with pytest.raises(VoyageError) as raised:
        await voyage.embed()

    assert str(raised.value) == f"POST /embeddings -> 400 {refusal[:200]}"
    assert f"Model {UNKNOWN_MODEL} is not supported" in str(raised.value)
    assert (len(voyage.requests), voyage.sleeps) == (1, [])


@pytest.mark.anyio
async def test_a_connection_that_keeps_failing_names_the_error() -> None:
    def refuse() -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    voyage = Voyage(refuse, refuse, refuse)

    refused = r"^POST /embeddings -> ConnectError: connection refused$"
    with pytest.raises(VoyageError, match=refused):
        await voyage.embed()

    assert len(voyage.requests) == 3


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"detail": "ok"}, r"200 with a body that is not a list of embeddings: "),
        (
            {**TWO_DOCUMENTS, "model": "voyage-4-lite"},
            r"200 from model voyage-4-lite, not voyage-4$",
        ),
        (
            {**TWO_DOCUMENTS, "data": recorded_data()[:1]},
            r"200 whose indexes are not one per text of the 2 sent$",
        ),
    ],
    ids=["not embeddings", "another model", "a text without its vector"],
)
@pytest.mark.anyio
async def test_an_answer_that_is_not_the_texts_embeddings_fails(
    body: dict[str, object], reason: str
) -> None:
    with pytest.raises(VoyageError, match=rf"^POST /embeddings -> {reason}"):
        await Voyage(answer(body)).embed()


@pytest.mark.anyio
async def test_a_question_is_posted_as_a_query_and_gives_one_vector() -> None:
    voyage = Voyage(answer({**TWO_DOCUMENTS, "data": recorded_data()[:1]}))

    async with httpx2.AsyncClient(
        base_url="https://voyage.test/v1", transport=httpx2.MockTransport(voyage)
    ) as http:
        embedder = VoyageEmbedder(
            http, SlidingWindowRateLimiter([RateLimit(1000, 60)]), RETRY, MODEL, sleep=voyage.sleep
        )
        vector = await embedder.embed_query("When is the safety car deployed?")

    assert list(vector) == recorded_vectors()[0]
    assert json.loads(voyage.requests[0].content) == {
        "input": ["When is the safety car deployed?"],
        "model": "voyage-4",
        "input_type": "query",
        "output_dimension": 1024,
        "truncation": False,
    }
