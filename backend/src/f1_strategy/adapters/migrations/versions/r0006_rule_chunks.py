"""The editions of the regulations split into chunks, and each chunk's embedding (ADR 0024).

A chunk without an embedding is waiting for the next embed run. Its model is stored with it, and
its dimension is the column's: changing either is a new migration and a re-embedding (ADR 0002).
The vectors are normalized, so inner product ranks them as cosine does.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"

STATEMENTS = (
    "CREATE EXTENSION IF NOT EXISTS vector",
    "CREATE TYPE rules_document AS ENUM ('sporting', 'sporting_section_b')",
    """
    CREATE TABLE rule_edition (
        edition_key text PRIMARY KEY,
        season integer NOT NULL,
        document rules_document NOT NULL,
        issue integer NOT NULL CHECK (issue > 0),
        revision integer NOT NULL CHECK (revision > 0),
        issue_date date NOT NULL,
        url text NOT NULL,
        sha256 text NOT NULL,
        chunker_version text NOT NULL,
        UNIQUE (season, document, issue, revision)
    )
    """,
    """
    CREATE TABLE rule_chunk (
        edition_key text NOT NULL REFERENCES rule_edition ON DELETE CASCADE,
        number text NOT NULL,
        part integer NOT NULL CHECK (part > 0),
        title text NOT NULL,
        page integer NOT NULL CHECK (page > 0),
        text text NOT NULL,
        content_hash text NOT NULL,
        embedding vector(1024),
        embedding_model text,
        PRIMARY KEY (edition_key, number, part),
        CONSTRAINT embedding_has_model CHECK (num_nulls(embedding, embedding_model) IN (0, 2))
    )
    """,
    "CREATE INDEX rule_chunk_embedding ON rule_chunk USING hnsw (embedding vector_ip_ops)",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)
