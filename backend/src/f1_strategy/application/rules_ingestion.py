from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from f1_strategy.domain.rules import RuleEdition


class RulesSource(Protocol):
    async def download(self, edition: RuleEdition) -> bytes: ...


class RulesStore(Protocol):
    async def contains(self, edition: RuleEdition) -> bool: ...

    async def put(self, edition: RuleEdition, content: bytes, fetched_at: datetime) -> None: ...


@dataclass(frozen=True)
class RulesIngestionReport:
    editions: int
    fetched: int

    @property
    def already_stored(self) -> int:
        return self.editions - self.fetched


class NoEditionsError(LookupError):
    pass


class EditionHashMismatchError(ValueError):
    pass


class IngestRules:
    def __init__(
        self, source: RulesSource, store: RulesStore, manifest: Sequence[RuleEdition]
    ) -> None:
        self._source = source
        self._store = store
        self._manifest = manifest

    async def __call__(self, year: int, now: datetime) -> RulesIngestionReport:
        editions = [edition for edition in self._manifest if edition.season == year]
        if not editions:
            raise NoEditionsError(f"the rules manifest lists no edition of {year}")
        fetched = 0
        for edition in editions:
            if await self._store.contains(edition):
                continue
            content = await self._source.download(edition)
            if edition.differs_from(content):
                raise EditionHashMismatchError(
                    f"edition {edition.key} downloaded from {edition.url} does not match "
                    f"the manifest's sha256 {edition.sha256}"
                )
            await self._store.put(edition, content, now)
            fetched += 1
        return RulesIngestionReport(editions=len(editions), fetched=fetched)
