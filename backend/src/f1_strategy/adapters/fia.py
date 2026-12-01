import asyncio
from collections.abc import Awaitable, Callable
from http import HTTPStatus

from f1_strategy.adapters.http_client import HttpClient, HttpTransportError, RetryingGet
from f1_strategy.domain.retry import RetryPolicy
from f1_strategy.domain.rules import RuleEdition

ERROR_BODY_PREVIEW_CHARS = 200


class FiaError(Exception):
    def __init__(self, edition: RuleEdition, reason: str) -> None:
        super().__init__(f"GET {edition.url} for edition {edition.key} -> {reason}")
        self.edition = edition


class FiaClient:
    def __init__(
        self,
        http: HttpClient,
        retry: RetryPolicy,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._get = RetryingGet(http, retry, sleep)

    async def download(self, edition: RuleEdition) -> bytes:
        outcome = await self._get(edition.url)
        if isinstance(outcome, HttpTransportError):
            raise FiaError(edition, f"{type(outcome).__name__}: {outcome}") from outcome
        if outcome.status_code != HTTPStatus.OK:
            preview = outcome.text[:ERROR_BODY_PREVIEW_CHARS]
            raise FiaError(edition, f"{outcome.status_code} {preview}")
        return outcome.content
