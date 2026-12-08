import asyncio
from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus

import httpx2

from f1_strategy.domain.retry import RetryPolicy

RETRYABLE_STATUSES = frozenset(
    {
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.INTERNAL_SERVER_ERROR,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
        HTTPStatus.GATEWAY_TIMEOUT,
    }
)

type HttpTransport = httpx2.AsyncBaseTransport
type HttpClient = httpx2.AsyncClient
type HttpResponse = httpx2.Response
HttpTransportError = httpx2.TransportError
type HttpOutcome = HttpResponse | HttpTransportError


def http_client(
    timeout_s: float,
    transport: HttpTransport | None,
    base_url: str = "",
    headers: Mapping[str, str] | None = None,
) -> HttpClient:
    """A closed client; open it with `async with`. A transport replaces the network in tests."""
    return httpx2.AsyncClient(
        base_url=base_url, timeout=timeout_s, transport=transport, headers=headers
    )


async def _unpaced() -> None:
    return None


class _Retrying:
    """A request retried with backoff on a transport error or a retryable status; `pace` is
    awaited before every attempt, so a rate limit counts the retries too."""

    def __init__(
        self,
        client: HttpClient,
        retry: RetryPolicy,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        pace: Callable[[], Awaitable[None]] = _unpaced,
    ) -> None:
        self._client = client
        self._retry = retry
        self._sleep = sleep
        self._pace = pace

    async def _retried(self, send: Callable[[], Awaitable[HttpResponse]]) -> HttpOutcome:
        attempt = 1
        while True:
            await self._pace()
            outcome = await _outcome(send)
            if attempt == self._retry.max_attempts or not _is_retryable(outcome):
                return outcome
            await self._sleep(self._retry.backoff_s(attempt))
            attempt += 1


class RetryingGet(_Retrying):
    async def __call__(self, url: str) -> HttpOutcome:
        return await self._retried(lambda: self._client.get(url))


class RetryingPost(_Retrying):
    async def __call__(self, url: str, body: Mapping[str, object]) -> HttpOutcome:
        return await self._retried(lambda: self._client.post(url, json=body))


async def _outcome(send: Callable[[], Awaitable[HttpResponse]]) -> HttpOutcome:
    try:
        return await send()
    except httpx2.TransportError as error:
        return error


def _is_retryable(outcome: HttpOutcome) -> bool:
    if isinstance(outcome, httpx2.TransportError):
        return True
    return outcome.status_code in RETRYABLE_STATUSES
