import hashlib
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from datetime import date

import psycopg
import pytest

from f1_strategy.adapters.clean_store import Pool, connection_pool
from f1_strategy.adapters.migrate import upgrade
from f1_strategy.adapters.rule_store import PostgresRuleIndex
from f1_strategy.application.embedding import (
    ChunkEmbedding,
    EditionNotIngestedError,
    EditionReport,
    Embedder,
    EmbeddingModel,
    EmbeddingPolicy,
    EmbeddingReport,
    EmbeddingShapeError,
    EmbedRules,
    Vector,
)
from f1_strategy.application.rules_ingestion import NoEditionsError
from f1_strategy.domain.rules import RuleChunk, RuleEdition, RulesDocument
from tests.postgres import CONNECT_TIMEOUT_S, fresh_database

DIMENSION = 1024
MODEL = EmbeddingModel("voyage-4", DIMENSION)
POLICY = EmbeddingPolicy(MODEL, chunker_version="1", batch_size=2)
NEW_CHUNKER = replace(POLICY, chunker_version="2")
EDITION = RuleEdition(
    season=2024,
    document=RulesDocument.SPORTING,
    issue=6,
    revision=1,
    issue_date=date(2024, 4, 30),
    url="https://www.fia.com/sites/default/files/issue_6.pdf",
    sha256=hashlib.sha256(b"issue 6").hexdigest(),
)
NEXT_SEASON = replace(EDITION, season=2025, issue=1)
HEADER = ("2024 Formula 1 Sporting Regulations", "(c)2024 FIA Issue 6")
DRIVER = "The safety car will be driven by an experienced circuit driver."
NEUTRALISE = "The safety car will be brought into operation to neutralise a race."
PIT_EXIT = "The pit exit will be closed."
SAFETY_CAR = ("1) SAFETY CAR", f"1.1 {DRIVER}", f"1.2 {NEUTRALISE}")
PIT_LANE = ("2) PIT LANE", f"2.1 {PIT_EXIT}")


def page(*lines: str) -> str:
    return "\n".join((*HEADER, *lines))


PAGES = (page(*SAFETY_CAR), page(*PIT_LANE))


class Pages:
    def __init__(self, pages: dict[str, tuple[str, ...]]) -> None:
        self._pages = pages
        self.read: list[str] = []

    async def pages(self, edition: RuleEdition) -> tuple[str, ...] | None:
        self.read.append(edition.key)
        return self._pages.get(edition.key)


def unit_vector(text: str) -> Vector:
    index = int(hashlib.sha256(text.encode()).hexdigest(), 16) % DIMENSION
    return tuple(1.0 if position == index else 0.0 for position in range(DIMENSION))


class RecordingEmbedder:
    def __init__(self, fail_on_batch: int | None = None) -> None:
        self.sent: list[list[str]] = []
        self._fail_on_batch = fail_on_batch

    async def embed_documents(self, texts: Sequence[str]) -> tuple[Vector, ...]:
        if len(self.sent) == self._fail_on_batch:
            raise ConnectionError("the embedder is down")
        self.sent.append(list(texts))
        return tuple(unit_vector(text) for text in texts)

    @property
    def embedded(self) -> list[str]:
        return [text for batch in self.sent for text in batch]


class ShapedEmbedder:
    def __init__(self, vectors: tuple[Vector, ...]) -> None:
        self._vectors = vectors

    async def embed_documents(self, texts: Sequence[str]) -> tuple[Vector, ...]:
        return self._vectors


@pytest.fixture
def postgres_uri(postgres_server_uri: str) -> str:
    uri = fresh_database(postgres_server_uri)
    upgrade(uri, CONNECT_TIMEOUT_S)
    return uri


@pytest.fixture
async def pool(postgres_uri: str) -> AsyncIterator[Pool]:
    pool: Pool = connection_pool(postgres_uri, max_size=1, connect_timeout_s=CONNECT_TIMEOUT_S)
    async with pool:
        yield pool


def embed(
    pool: Pool, pages: Pages, embedder: Embedder, policy: EmbeddingPolicy = POLICY
) -> EmbedRules:
    return EmbedRules(pages, PostgresRuleIndex(pool), embedder, (EDITION, NEXT_SEASON), policy)


def chunks(postgres_uri: str) -> list[tuple[object, ...]]:
    with psycopg.connect(postgres_uri, connect_timeout=CONNECT_TIMEOUT_S) as connection:
        return connection.execute(
            """SELECT edition_key, number, part, title, page, text, embedding_model,
                   embedding IS NOT NULL
               FROM rule_chunk ORDER BY number, part"""
        ).fetchall()


def embedded_flags(postgres_uri: str) -> list[object]:
    return [row[7] for row in chunks(postgres_uri)]


def report(*, split: bool, embedded: int) -> EmbeddingReport:
    return EmbeddingReport((EditionReport(EDITION.key, split, embedded),))


@pytest.mark.anyio
async def test_the_first_run_splits_and_embeds_every_chunk_of_the_season_in_batches(
    pool: Pool, postgres_uri: str
) -> None:
    embedder = RecordingEmbedder()

    result = await embed(pool, Pages({EDITION.key: PAGES}), embedder)(2024)

    assert result == report(split=True, embedded=3)
    assert embedder.sent == [
        [f"SAFETY CAR\n{DRIVER}", f"SAFETY CAR\n{NEUTRALISE}"],
        [f"PIT LANE\n{PIT_EXIT}"],
    ]
    key = EDITION.key
    assert chunks(postgres_uri) == [
        (key, "1.1", 1, "SAFETY CAR", 1, DRIVER, "voyage-4", True),
        (key, "1.2", 1, "SAFETY CAR", 1, NEUTRALISE, "voyage-4", True),
        (key, "2.1", 1, "PIT LANE", 2, PIT_EXIT, "voyage-4", True),
    ]


@pytest.mark.anyio
async def test_a_rerun_reads_no_edition_and_embeds_nothing(pool: Pool) -> None:
    pages = Pages({EDITION.key: PAGES})
    await embed(pool, pages, RecordingEmbedder())(2024)
    embedder = RecordingEmbedder()

    result = await embed(pool, pages, embedder)(2024)

    assert result == report(split=False, embedded=0)
    assert (pages.read, embedder.sent) == ([EDITION.key], [])


@pytest.mark.anyio
async def test_a_new_chunker_embeds_only_the_chunk_whose_text_changed(
    pool: Pool, postgres_uri: str
) -> None:
    await embed(pool, Pages({EDITION.key: PAGES}), RecordingEmbedder())(2024)
    changed = "The safety car may be brought into operation."
    resplit = (page(*SAFETY_CAR[:2]), page(f"1.2 {changed}", *PIT_LANE))
    embedder = RecordingEmbedder()

    result = await embed(pool, Pages({EDITION.key: resplit}), embedder, NEW_CHUNKER)(2024)

    assert result == report(split=True, embedded=1)
    assert embedder.embedded == [f"SAFETY CAR\n{changed}"]
    assert [(row[1], row[4], row[5], row[7]) for row in chunks(postgres_uri)] == [
        ("1.1", 1, DRIVER, True),
        ("1.2", 2, changed, True),
        ("2.1", 2, PIT_EXIT, True),
    ]


@pytest.mark.anyio
async def test_a_chunk_the_new_split_has_not_is_deleted(pool: Pool, postgres_uri: str) -> None:
    await embed(pool, Pages({EDITION.key: PAGES}), RecordingEmbedder())(2024)
    embedder = RecordingEmbedder()

    shorter = Pages({EDITION.key: (page(*SAFETY_CAR),)})

    result = await embed(pool, shorter, embedder, NEW_CHUNKER)(2024)

    assert result == report(split=True, embedded=0)
    assert [row[1] for row in chunks(postgres_uri)] == ["1.1", "1.2"]


@pytest.mark.anyio
async def test_a_new_model_embeds_every_chunk_again_without_splitting(
    pool: Pool, postgres_uri: str
) -> None:
    pages = Pages({EDITION.key: PAGES})
    await embed(pool, pages, RecordingEmbedder())(2024)
    embedder = RecordingEmbedder()

    result = await embed(
        pool, pages, embedder, replace(POLICY, model=EmbeddingModel("voyage-5", DIMENSION))
    )(2024)

    assert result == report(split=False, embedded=3)
    assert (pages.read, len(embedder.embedded)) == ([EDITION.key], 3)
    assert {row[6] for row in chunks(postgres_uri)} == {"voyage-5"}


@pytest.mark.anyio
async def test_a_run_that_stops_halfway_is_resumed_by_the_next(pool: Pool) -> None:
    pages = Pages({EDITION.key: PAGES})
    with pytest.raises(ConnectionError, match=r"^the embedder is down$"):
        await embed(pool, pages, RecordingEmbedder(fail_on_batch=1))(2024)
    embedder = RecordingEmbedder()

    result = await embed(pool, pages, embedder)(2024)

    assert result == report(split=False, embedded=1)
    assert embedder.embedded == [f"PIT LANE\n{PIT_EXIT}"]
    assert pages.read == [EDITION.key]


@pytest.mark.anyio
async def test_a_changed_manifest_entry_splits_the_edition_again_and_keeps_its_vectors(
    pool: Pool, postgres_uri: str
) -> None:
    pages = Pages({EDITION.key: PAGES})
    await embed(pool, pages, RecordingEmbedder())(2024)
    moved = replace(EDITION, url="https://www.fia.com/system/files/issue_6.pdf")
    embedder = RecordingEmbedder()

    result = await EmbedRules(pages, PostgresRuleIndex(pool), embedder, (moved,), POLICY)(2024)

    assert result == report(split=True, embedded=0)
    assert (pages.read, embedder.sent) == ([EDITION.key, EDITION.key], [])
    assert embedded_flags(postgres_uri) == [True, True, True]


@pytest.mark.anyio
async def test_an_edition_not_ingested_names_the_command_that_stores_it(pool: Pool) -> None:
    with pytest.raises(
        EditionNotIngestedError,
        match=r"^edition 2024:sporting:6:1 is not stored; run make ingest-rules first$",
    ):
        await embed(pool, Pages({}), RecordingEmbedder())(2024)


@pytest.mark.anyio
async def test_a_season_without_editions_is_refused(pool: Pool) -> None:
    with pytest.raises(NoEditionsError, match=r"^the rules manifest lists no edition of 2023$"):
        await embed(pool, Pages({}), RecordingEmbedder())(2023)


def basis(dimension: int, length: float = 1.0) -> Vector:
    return (length, *(0.0,) * (dimension - 1))


@pytest.mark.parametrize(
    ("vectors", "message"),
    [
        ((basis(DIMENSION),), r"^2 chunks were sent, 1 came back$"),
        ((basis(DIMENSION), basis(512)), r"^a vector has 512 dimensions, not 1024$"),
        ((basis(DIMENSION), basis(DIMENSION, 1.01)), r"^a vector has length 1.010000, not 1$"),
    ],
    ids=["missing vector", "wrong dimension", "not normalized"],
)
@pytest.mark.anyio
async def test_vectors_of_the_wrong_shape_are_refused_and_nothing_is_saved(
    pool: Pool, postgres_uri: str, vectors: tuple[Vector, ...], message: str
) -> None:
    with pytest.raises(EmbeddingShapeError, match=message):
        await embed(pool, Pages({EDITION.key: PAGES}), ShapedEmbedder(vectors))(2024)

    assert embedded_flags(postgres_uri) == [False, False, False]


@pytest.mark.anyio
async def test_a_vector_within_the_tolerance_of_length_one_is_accepted(
    pool: Pool, postgres_uri: str
) -> None:
    single = Pages({EDITION.key: (page(*SAFETY_CAR[:2]),)})

    await embed(pool, single, ShapedEmbedder((basis(DIMENSION, 1.0009),)))(2024)

    assert embedded_flags(postgres_uri) == [True]


@pytest.mark.anyio
async def test_an_embedding_of_text_that_changed_since_it_was_read_is_not_saved(
    pool: Pool, postgres_uri: str
) -> None:
    index = PostgresRuleIndex(pool)
    rule = RuleChunk("1.1", 1, "SAFETY CAR", 1, DRIVER)
    rewritten = replace(rule, text="The safety car is driven by a new driver.")
    await index.replace(EDITION, "1", [rule])
    (read,) = await index.pending(EDITION.key, MODEL)
    await index.replace(EDITION, "1", [rewritten])

    await index.save(
        EDITION.key, MODEL, [ChunkEmbedding("1.1", 1, read.content_hash, unit_vector(DRIVER))]
    )

    assert read == rule
    assert embedded_flags(postgres_uri) == [False]
    assert await index.pending(EDITION.key, MODEL) == (rewritten,)


@pytest.mark.anyio
async def test_an_edition_never_split_is_not_stored(pool: Pool) -> None:
    assert await PostgresRuleIndex(pool).stored(EDITION.key) is None


def test_the_vectors_are_indexed_for_inner_product(postgres_uri: str) -> None:
    with psycopg.connect(postgres_uri, connect_timeout=CONNECT_TIMEOUT_S) as connection:
        definitions = connection.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'rule_chunk_embedding'"
        ).fetchall()

    assert definitions == [
        (
            "CREATE INDEX rule_chunk_embedding ON public.rule_chunk"
            " USING hnsw (embedding vector_ip_ops)",
        )
    ]
