import hashlib
from datetime import UTC, date, datetime

import pytest

from f1_strategy.application.rules_ingestion import (
    EditionHashMismatchError,
    IngestRules,
    NoEditionsError,
    RulesIngestionReport,
)
from f1_strategy.domain.rules import RuleEdition, RulesDocument

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def edition(season: int, issue: int, content: bytes) -> RuleEdition:
    return RuleEdition(
        season=season,
        document=RulesDocument.SPORTING,
        issue=issue,
        revision=1,
        issue_date=date(season - 1, 9, issue),
        url=f"https://www.fia.com/sites/default/files/{season}_issue_{issue}.pdf",
        sha256=hashlib.sha256(content).hexdigest(),
    )


FIRST = edition(2024, 1, b"first")
SECOND = edition(2024, 2, b"second")
NEXT_SEASON = edition(2025, 1, b"next")
MANIFEST = (FIRST, SECOND, NEXT_SEASON)
PUBLISHED = {FIRST.url: b"first", SECOND.url: b"second", NEXT_SEASON.url: b"next"}


class Fia:
    def __init__(self, published: dict[str, bytes]) -> None:
        self._published = published
        self.downloaded: list[str] = []

    async def download(self, rule_edition: RuleEdition) -> bytes:
        self.downloaded.append(rule_edition.key)
        return self._published[rule_edition.url]


class Store:
    def __init__(self) -> None:
        self.stored: dict[str, tuple[bytes, datetime]] = {}

    async def contains(self, rule_edition: RuleEdition) -> bool:
        return rule_edition.key in self.stored

    async def put(self, rule_edition: RuleEdition, content: bytes, fetched_at: datetime) -> None:
        self.stored[rule_edition.key] = (content, fetched_at)


@pytest.mark.anyio
async def test_each_edition_of_the_season_is_downloaded_and_stored_as_received() -> None:
    fia, store = Fia(PUBLISHED), Store()

    report = await IngestRules(fia, store, MANIFEST)(2024, NOW)

    assert report == RulesIngestionReport(editions=2, fetched=2)
    assert fia.downloaded == ["2024:sporting:1:1", "2024:sporting:2:1"]
    assert store.stored == {
        "2024:sporting:1:1": (b"first", NOW),
        "2024:sporting:2:1": (b"second", NOW),
    }


@pytest.mark.anyio
async def test_a_resumed_run_downloads_only_what_the_store_lacks() -> None:
    fia, store = Fia(PUBLISHED), Store()
    store.stored[FIRST.key] = (b"first", NOW)

    report = await IngestRules(fia, store, MANIFEST)(2024, NOW)
    rerun = await IngestRules(fia, store, MANIFEST)(2024, NOW)

    assert (report.fetched, report.already_stored) == (1, 1)
    assert (rerun.fetched, rerun.already_stored) == (0, 2)
    assert fia.downloaded == ["2024:sporting:2:1"]


@pytest.mark.anyio
async def test_a_hash_that_differs_fails_the_run_naming_the_edition_and_stores_nothing_of_it() -> (
    None
):
    fia, store = Fia({**PUBLISHED, SECOND.url: b"second, changed"}), Store()

    with pytest.raises(EditionHashMismatchError) as failure:
        await IngestRules(fia, store, MANIFEST)(2024, NOW)

    assert str(failure.value) == (
        f"edition 2024:sporting:2:1 downloaded from {SECOND.url} does not match "
        f"the manifest's sha256 {SECOND.sha256}"
    )
    assert list(store.stored) == ["2024:sporting:1:1"]


@pytest.mark.anyio
async def test_a_season_the_manifest_does_not_list_fails_without_downloading() -> None:
    fia = Fia(PUBLISHED)

    with pytest.raises(NoEditionsError, match="the rules manifest lists no edition of 2023"):
        await IngestRules(fia, Store(), MANIFEST)(2023, NOW)

    assert fia.downloaded == []
