from datetime import date

import httpx2
import pytest

from f1_strategy.adapters.fia import FiaClient, FiaError
from f1_strategy.domain.retry import RetryPolicy
from f1_strategy.domain.rules import RuleEdition, RulesDocument

PDF = b"%PDF-1.7 synthetic"
EDITION = RuleEdition(
    season=2024,
    document=RulesDocument.SPORTING,
    issue=7,
    revision=1,
    issue_date=date(2024, 7, 31),
    url="https://www.fia.com/sites/default/files/issue_7.pdf",
    sha256="a" * 64,
)

type Reply = httpx2.Response | httpx2.TransportError


class Server:
    def __init__(self, replies: list[Reply]) -> None:
        self._replies = replies
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = self._replies[min(len(self.requests), len(self._replies)) - 1]
        if isinstance(reply, httpx2.TransportError):
            raise reply
        return reply


class Sleeps:
    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


async def download(server: Server, sleeps: Sleeps, max_attempts: int = 3) -> bytes:
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server)) as http:
        client = FiaClient(http, RetryPolicy(max_attempts, backoff_base_s=1.0), sleep=sleeps)
        return await client.download(EDITION)


@pytest.mark.anyio
async def test_the_pdf_is_downloaded_from_the_editions_url_byte_for_byte() -> None:
    server = Server([httpx2.Response(200, content=PDF)])

    content = await download(server, Sleeps())

    assert content == PDF
    assert [str(request.url) for request in server.requests] == [EDITION.url]


@pytest.mark.parametrize(
    "transient",
    [httpx2.Response(503, text="busy"), httpx2.ConnectError("connection refused")],
)
@pytest.mark.anyio
async def test_a_transient_failure_is_retried_with_backoff(transient: Reply) -> None:
    server, sleeps = Server([transient, transient, httpx2.Response(200, content=PDF)]), Sleeps()

    assert await download(server, sleeps) == PDF
    assert sleeps.seconds == [1.0, 2.0]


@pytest.mark.anyio
async def test_a_missing_file_fails_at_once_and_names_the_edition() -> None:
    server, sleeps = Server([httpx2.Response(404, text="<html>Page not found")]), Sleeps()

    with pytest.raises(FiaError) as failure:
        await download(server, sleeps)

    assert str(failure.value) == (
        f"GET {EDITION.url} for edition 2024:sporting:7:1 -> 404 <html>Page not found"
    )
    assert failure.value.edition == EDITION
    assert sleeps.seconds == []


@pytest.mark.anyio
async def test_retries_stop_at_the_attempt_limit() -> None:
    server, sleeps = Server([httpx2.ConnectError("connection refused")]), Sleeps()

    with pytest.raises(FiaError, match=r"-> ConnectError: connection refused$"):
        await download(server, sleeps, max_attempts=2)

    assert len(server.requests) == 2
