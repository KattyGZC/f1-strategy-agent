"""The chunks of each edition of the regulations and their embeddings in pgvector (ADR 0024)."""

from collections.abc import Sequence

from f1_strategy.adapters.clean_store import Pool
from f1_strategy.application.embedding import (
    ChunkEmbedding,
    EmbeddingModel,
    ScoredChunk,
    StoredEdition,
    Vector,
)
from f1_strategy.domain.rules import RuleChunk, RuleEdition, RulesDocument

STORED_QUERY = """
    SELECT season, document, issue, revision, issue_date, url, sha256, chunker_version
    FROM rule_edition WHERE edition_key = %s
"""
# Both reads select a chunk's columns in the order of RuleChunk's fields.
# A chunk is embedded by a model when it has that model's vector, of the column's dimension.
PENDING_QUERY = """
    SELECT number, part, title, page, text FROM rule_chunk
    WHERE edition_key = %(edition_key)s AND (
        embedding IS NULL OR embedding_model <> %(model)s
        OR vector_dims(embedding) <> %(dimension)s
    )
    ORDER BY page, number, part
"""
# Ranked exactly within the edition: an approximate index scan filtered to one edition can
# return fewer than top_k rows, since pgvector applies the filter after the index scan.
SEARCH_QUERY = """
    WITH edition AS MATERIALIZED (
        SELECT number, part, title, page, text, embedding FROM rule_chunk
        WHERE edition_key = %(edition_key)s AND embedding_model = %(model)s
            AND vector_dims(embedding) = %(dimension)s
    )
    SELECT number, part, title, page, text, -(embedding <#> %(query)s::vector)
    FROM edition ORDER BY embedding <#> %(query)s::vector, number, part LIMIT %(top_k)s
"""
SAVE_EDITION = """
    INSERT INTO rule_edition (edition_key, season, document, issue, revision, issue_date, url,
        sha256, chunker_version)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (edition_key) DO UPDATE SET
        season = EXCLUDED.season, document = EXCLUDED.document, issue = EXCLUDED.issue,
        revision = EXCLUDED.revision, issue_date = EXCLUDED.issue_date, url = EXCLUDED.url,
        sha256 = EXCLUDED.sha256, chunker_version = EXCLUDED.chunker_version
"""
DELETE_GONE_CHUNKS = """
    DELETE FROM rule_chunk WHERE edition_key = %s
        AND (number, part) NOT IN (SELECT * FROM unnest(%s::text[], %s::integer[]))
"""
SAVE_CHUNK = """
    INSERT INTO rule_chunk AS c (edition_key, number, part, title, page, text, content_hash)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (edition_key, number, part) DO UPDATE SET
        title = EXCLUDED.title, page = EXCLUDED.page, text = EXCLUDED.text,
        content_hash = EXCLUDED.content_hash,
        embedding = CASE WHEN c.content_hash = EXCLUDED.content_hash THEN c.embedding END,
        embedding_model =
            CASE WHEN c.content_hash = EXCLUDED.content_hash THEN c.embedding_model END
"""
SAVE_EMBEDDING = """
    UPDATE rule_chunk SET embedding = %s::vector, embedding_model = %s
    WHERE edition_key = %s AND number = %s AND part = %s AND content_hash = %s
"""


class PostgresRuleIndex:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def stored(self, edition_key: str) -> StoredEdition | None:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(STORED_QUERY, [edition_key])
            row = await cursor.fetchone()
        if row is None:
            return None
        season, document, issue, revision, issue_date, url, sha256, version = row
        edition = RuleEdition(
            season=int(season),
            document=RulesDocument(str(document)),
            issue=int(issue),
            revision=int(revision),
            issue_date=issue_date,
            url=str(url),
            sha256=str(sha256),
        )
        return StoredEdition(edition, str(version))

    async def replace(
        self, edition: RuleEdition, chunker_version: str, chunks: Sequence[RuleChunk]
    ) -> None:
        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute(SAVE_EDITION, _edition_row(edition, chunker_version))
            await connection.execute(
                DELETE_GONE_CHUNKS,
                [edition.key, [chunk.number for chunk in chunks], [chunk.part for chunk in chunks]],
            )
            async with connection.cursor() as cursor:
                await cursor.executemany(
                    SAVE_CHUNK, [_chunk_row(edition.key, chunk) for chunk in chunks]
                )

    async def pending(self, edition_key: str, model: EmbeddingModel) -> tuple[RuleChunk, ...]:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(PENDING_QUERY, _keyed(edition_key, model))
            rows = await cursor.fetchall()
        return tuple(RuleChunk(*row) for row in rows)

    async def search(
        self, edition_key: str, model: EmbeddingModel, query: Vector, top_k: int
    ) -> tuple[ScoredChunk, ...]:
        """The edition's `top_k` chunks nearest the query, ties by number and part; none when
        the edition has no chunk embedded by `model`."""
        parameters = {**_keyed(edition_key, model), "query": _vector_literal(query), "top_k": top_k}
        async with self._pool.connection() as connection:
            cursor = await connection.execute(SEARCH_QUERY, parameters)
            rows = await cursor.fetchall()
        return tuple(ScoredChunk(RuleChunk(*row[:-1]), row[-1]) for row in rows)

    async def save(
        self, edition_key: str, model: EmbeddingModel, embeddings: Sequence[ChunkEmbedding]
    ) -> None:
        rows = [
            (_vector_literal(one.vector), model.name, edition_key, one.number, one.part,
             one.content_hash)
            for one in embeddings
        ]  # fmt: skip
        async with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            await cursor.executemany(SAVE_EMBEDDING, rows)


def _keyed(edition_key: str, model: EmbeddingModel) -> dict[str, object]:
    return {"edition_key": edition_key, "model": model.name, "dimension": model.dimension}


def _edition_row(edition: RuleEdition, chunker_version: str) -> tuple[object, ...]:
    return (
        edition.key, edition.season, str(edition.document), edition.issue, edition.revision,
        edition.issue_date, edition.url, edition.sha256, chunker_version,
    )  # fmt: skip


def _chunk_row(edition_key: str, chunk: RuleChunk) -> tuple[object, ...]:
    return (
        edition_key, chunk.number, chunk.part, chunk.title, chunk.page, chunk.text,
        chunk.content_hash,
    )  # fmt: skip


def _vector_literal(vector: Vector) -> str:
    """pgvector's text form; the driver has no type for a vector without pgvector's package."""
    return "[" + ",".join(repr(value) for value in vector) + "]"
