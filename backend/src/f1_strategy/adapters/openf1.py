import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from http import HTTPStatus

from f1_strategy.adapters.http_client import (
    HttpClient,
    HttpOutcome,
    HttpResponse,
    HttpTransportError,
    RetryingGet,
)
from f1_strategy.adapters.rate_limit import SlidingWindowRateLimiter
from f1_strategy.domain.openf1 import JsonObject, RawRequest, RawResponse
from f1_strategy.domain.retry import RetryPolicy

# OpenF1 answers an empty result with 404 and this body, not with [] (curl, 2026-10-26).
NO_RESULTS_DETAIL = "No results found."
ERROR_BODY_PREVIEW_CHARS = 200


class OpenF1Error(Exception):
    def __init__(self, request: RawRequest, reason: str) -> None:
        super().__init__(f"GET /{request.key} -> {reason}")
        self.request = request


class OpenF1Client:
    def __init__(
        self,
        http: HttpClient,
        limiter: SlidingWindowRateLimiter,
        retry: RetryPolicy,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._get = RetryingGet(http, retry, sleep, pace=limiter.acquire)
        self._clock = clock

    async def fetch(self, request: RawRequest) -> RawResponse:
        outcome = await self._get(f"/{request.endpoint}?{request.query}")
        return RawResponse(request, _rows(request, outcome), self._clock())


def _rows(request: RawRequest, outcome: HttpOutcome) -> list[JsonObject]:
    if isinstance(outcome, HttpTransportError):
        raise OpenF1Error(request, f"{type(outcome).__name__}: {outcome}") from outcome
    response = outcome
    if response.status_code == HTTPStatus.NOT_FOUND and _detail(response) == NO_RESULTS_DETAIL:
        return []
    if response.status_code != HTTPStatus.OK:
        preview = response.text[:ERROR_BODY_PREVIEW_CHARS]
        raise OpenF1Error(request, f"{response.status_code} {preview}")
    body = _json(request, response)
    if not isinstance(body, list) or not all(isinstance(row, dict) for row in body):
        raise OpenF1Error(request, "200 with a body that is not a list of objects")
    return body


def _detail(response: HttpResponse) -> object:
    try:
        body: object = response.json()
    except ValueError:
        return None
    return body.get("detail") if isinstance(body, dict) else None


def _json(request: RawRequest, response: HttpResponse) -> object:
    try:
        body: object = response.json()
    except ValueError as error:
        raise OpenF1Error(request, "200 with a body that is not JSON") from error
    return body
