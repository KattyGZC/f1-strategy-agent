"""Voyage AI's embeddings endpoint over HTTP (ADR 0024), checked against
https://docs.voyageai.com/reference/embeddings-api on 2026-12-07."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum
from http import HTTPStatus

from pydantic import BaseModel, ValidationError

from f1_strategy.adapters.http_client import (
    HttpClient,
    HttpOutcome,
    HttpTransportError,
    RetryingPost,
)
from f1_strategy.adapters.rate_limit import SlidingWindowRateLimiter
from f1_strategy.application.embedding import EmbeddingModel, Vector
from f1_strategy.domain.retry import RetryPolicy

EMBEDDINGS_PATH = "/embeddings"
# "The maximum length of the list is 1,000" (the reference's `input`).
MAX_TEXTS_PER_REQUEST = 1000
ERROR_BODY_PREVIEW_CHARS = 200


class InputType(StrEnum):
    DOCUMENT = "document"
    QUERY = "query"


class VoyageError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(f"POST {EMBEDDINGS_PATH} -> {reason}")


class _Embedding(BaseModel):
    embedding: list[float]
    index: int


class _Embeddings(BaseModel):
    data: list[_Embedding]
    model: str


class VoyageEmbedder:
    def __init__(
        self,
        http: HttpClient,
        limiter: SlidingWindowRateLimiter,
        retry: RetryPolicy,
        model: EmbeddingModel,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._post = RetryingPost(http, retry, sleep, pace=limiter.acquire)
        self._model = model

    async def embed_documents(self, texts: Sequence[str]) -> tuple[Vector, ...]:
        return await self._embedded(texts, InputType.DOCUMENT)

    async def embed_query(self, text: str) -> Vector:
        (vector,) = await self._embedded([text], InputType.QUERY)
        return vector

    async def _embedded(self, texts: Sequence[str], input_type: InputType) -> tuple[Vector, ...]:
        body = {
            "input": list(texts),
            "model": self._model.name,
            "input_type": input_type,
            "output_dimension": self._model.dimension,
            # A text past the model's context fails instead of being embedded in part.
            "truncation": False,
        }
        return self._vectors(await self._post(EMBEDDINGS_PATH, body), len(texts))

    def _vectors(self, outcome: HttpOutcome, sent: int) -> tuple[Vector, ...]:
        if isinstance(outcome, HttpTransportError):
            raise VoyageError(f"{type(outcome).__name__}: {outcome}") from outcome
        response = outcome
        if response.status_code != HTTPStatus.OK:
            preview = response.text[:ERROR_BODY_PREVIEW_CHARS]
            raise VoyageError(f"{response.status_code} {preview}")
        try:
            embeddings = _Embeddings.model_validate_json(response.content)
        except ValidationError as error:
            reason = f"200 with a body that is not a list of embeddings: {error}"
            raise VoyageError(reason) from error
        if embeddings.model != self._model.name:
            raise VoyageError(f"200 from model {embeddings.model}, not {self._model.name}")
        # The reference does not say `data` comes in the order of `input`; `index` does.
        ordered = sorted(embeddings.data, key=lambda item: item.index)
        if [item.index for item in ordered] != list(range(sent)):
            raise VoyageError(f"200 whose indexes are not one per text of the {sent} sent")
        return tuple(tuple(item.embedding) for item in ordered)
