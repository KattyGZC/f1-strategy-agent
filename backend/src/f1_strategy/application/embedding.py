"""The sweep that keeps the chunks of each edition of the regulations, and their embeddings, in
step with the edition, the chunker and the embedding model (ADR 0024)."""

import asyncio
import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import batched
from typing import Protocol

from f1_strategy.application.rules_ingestion import NoEditionsError
from f1_strategy.domain.rules import RuleChunk, RuleEdition, split_edition

# Inner product ranks vectors as cosine does only when they have length 1 (ADR 0024); the
# tolerance leaves room for float rounding and refuses a vector that was never normalized.
UNIT_NORM_TOLERANCE = 1e-3

type Vector = tuple[float, ...]


class EditionNotIngestedError(LookupError):
    def __init__(self, edition: RuleEdition) -> None:
        super().__init__(f"edition {edition.key} is not stored; run make ingest-rules first")


class EmbeddingShapeError(ValueError):
    pass


@dataclass(frozen=True)
class EmbeddingModel:
    name: str
    dimension: int


@dataclass(frozen=True)
class EmbeddingPolicy:
    model: EmbeddingModel
    chunker_version: str
    batch_size: int


@dataclass(frozen=True)
class StoredEdition:
    edition: RuleEdition
    chunker_version: str


@dataclass(frozen=True)
class ChunkEmbedding:
    number: str
    part: int
    content_hash: str
    vector: Vector


class EditionPages(Protocol):
    async def pages(self, edition: RuleEdition) -> tuple[str, ...] | None:
        """The text of each page of the stored edition; None when it is not stored."""
        ...


@dataclass(frozen=True)
class ScoredChunk:
    """`score` is the cosine of the chunk's vector and the query's, 1 for the same direction."""

    chunk: RuleChunk
    score: float


class Embedder(Protocol):
    async def embed_documents(self, texts: Sequence[str]) -> tuple[Vector, ...]: ...


class QueryEmbedder(Protocol):
    async def embed_query(self, text: str) -> Vector: ...


class RuleIndex(Protocol):
    async def stored(self, edition_key: str) -> StoredEdition | None:
        """The edition as last split, and the chunker that split it."""
        ...

    async def replace(
        self, edition: RuleEdition, chunker_version: str, chunks: Sequence[RuleChunk]
    ) -> None:
        """The edition's chunks become these in one transaction; a chunk whose content hash
        is unchanged keeps its embedding."""
        ...

    async def pending(self, edition_key: str, model: EmbeddingModel) -> tuple[RuleChunk, ...]:
        """The edition's chunks not embedded by `model`, in order."""
        ...

    async def save(
        self, edition_key: str, model: EmbeddingModel, embeddings: Sequence[ChunkEmbedding]
    ) -> None:
        """A chunk whose content hash changed since it was read keeps waiting."""
        ...


@dataclass(frozen=True)
class EditionReport:
    edition_key: str
    split: bool
    embedded: int


@dataclass(frozen=True)
class EmbeddingReport:
    editions: tuple[EditionReport, ...]

    @property
    def split(self) -> int:
        return sum(1 for edition in self.editions if edition.split)

    @property
    def embedded(self) -> int:
        return sum(edition.embedded for edition in self.editions)


class EmbedRules:
    def __init__(
        self,
        pages: EditionPages,
        index: RuleIndex,
        embedder: Embedder,
        manifest: Sequence[RuleEdition],
        policy: EmbeddingPolicy,
    ) -> None:
        self._pages = pages
        self._index = index
        self._embedder = embedder
        self._manifest = manifest
        self._policy = policy

    async def __call__(self, year: int) -> EmbeddingReport:
        editions = [edition for edition in self._manifest if edition.season == year]
        if not editions:
            raise NoEditionsError(f"the rules manifest lists no edition of {year}")
        reports = [await self._edition(edition) for edition in editions]
        return EmbeddingReport(tuple(reports))

    async def _edition(self, edition: RuleEdition) -> EditionReport:
        model = self._policy.model
        stored = await self._index.stored(edition.key)
        split = stored != StoredEdition(edition, self._policy.chunker_version)
        if split:
            await self._split(edition)
        embedded = 0
        pending = await self._index.pending(edition.key, model)
        for batch in batched(pending, self._policy.batch_size):
            await self._index.save(edition.key, model, await self._embedded(batch))
            embedded += len(batch)
        return EditionReport(edition.key, split, embedded)

    async def _split(self, edition: RuleEdition) -> None:
        pages = await self._pages.pages(edition)
        if pages is None:
            raise EditionNotIngestedError(edition)
        # Splitting a whole edition is CPU work; a thread keeps the event loop free.
        chunks = await asyncio.to_thread(split_edition, edition, pages)
        await self._index.replace(edition, self._policy.chunker_version, chunks)

    async def _embedded(self, batch: Sequence[RuleChunk]) -> tuple[ChunkEmbedding, ...]:
        vectors = await self._embedder.embed_documents([chunk.embedding_input for chunk in batch])
        if len(vectors) != len(batch):
            raise EmbeddingShapeError(f"{len(batch)} chunks were sent, {len(vectors)} came back")
        for vector in vectors:
            _check_vector(vector, self._policy.model.dimension)
        return tuple(
            ChunkEmbedding(chunk.number, chunk.part, chunk.content_hash, vector)
            for chunk, vector in zip(batch, vectors, strict=True)
        )


def _check_vector(vector: Vector, dimension: int) -> None:
    if len(vector) != dimension:
        raise EmbeddingShapeError(f"a vector has {len(vector)} dimensions, not {dimension}")
    norm = math.sqrt(math.fsum(value * value for value in vector))
    if abs(norm - 1) > UNIT_NORM_TOLERANCE:
        raise EmbeddingShapeError(f"a vector has length {norm:.6f}, not 1")
