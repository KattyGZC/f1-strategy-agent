import math
from collections.abc import AsyncIterator, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from f1_strategy.adapters.assistant_tools import EditionNotEmbeddedError, RulesSearch, SearchRules
from f1_strategy.adapters.clean_store import (
    Pool,
    PostgresCleanStore,
    PostgresRaceFacts,
    connection_pool,
)
from f1_strategy.adapters.embeddings import VoyageError
from f1_strategy.adapters.migrate import upgrade
from f1_strategy.adapters.rule_store import PostgresRuleIndex
from f1_strategy.application.assistant import Empty, Found, Rejected, ResultBlock, ToolFailedError
from f1_strategy.application.embedding import ChunkEmbedding, EmbeddingModel, Vector
from f1_strategy.application.transform import Load, Version
from f1_strategy.domain.assistant import ArticleSource, ToolName
from f1_strategy.domain.clean import clean_session, content_hash
from f1_strategy.domain.rules import RuleChunk, RuleEdition, RulesDocument
from tests.postgres import CONNECT_TIMEOUT_S, fresh_database
from tests.samples import RACE, sample

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
BAHRAIN = clean_session(sample(RACE).raw())
RACE_KEY = int(RACE)
DIMENSION = 1024
MODEL = EmbeddingModel("voyage-4", DIMENSION)
SEARCH = RulesSearch(MODEL, top_k=5, min_score=0.4, excerpt_max_chars=40)


def edition(season: int, issue: int, issue_date: date) -> RuleEdition:
    return RuleEdition(
        season=season,
        document=RulesDocument.SPORTING,
        issue=issue,
        revision=1,
        issue_date=issue_date,
        url=f"https://www.fia.com/sites/default/files/{season}_issue_{issue}.pdf",
        sha256="a" * 64,
    )


ISSUE_5 = edition(2024, 5, date(2024, 2, 28))
ISSUE_6 = edition(2024, 6, date(2024, 4, 30))
NEXT_SEASON = edition(2025, 1, date(2024, 2, 29))
MANIFEST = (ISSUE_5, ISSUE_6, NEXT_SEASON)
NEUTRALISE = "The safety car may be brought into operation to neutralise a race."
DEPLOYED = RuleChunk("55.3", 1, "SAFETY CAR", 41, NEUTRALISE)
SIGNALLED = RuleChunk("55.4", 1, "SAFETY CAR", 41, "SAFETY CAR DEPLOYED will be shown.")
PIT_EXIT = RuleChunk("34.1", 1, "PIT LANE", 30, "The pit exit will be closed.")


def basis(*weights: float) -> Vector:
    norm = math.sqrt(sum(weight * weight for weight in weights))
    padded = (*weights, *(0.0,) * (DIMENSION - len(weights)))
    return tuple(weight / norm for weight in padded)


QUERY = basis(1)
# Scores against QUERY: 1, 0.707 and 0.
VECTORS: Mapping[str, Vector] = {"55.3": basis(1), "55.4": basis(1, 1), "34.1": basis(0, 1)}


class Questions:
    def __init__(self, vector: Vector = QUERY, error: VoyageError | None = None) -> None:
        self._vector = vector
        self._error = error
        self.asked: list[str] = []

    async def embed_query(self, text: str) -> Vector:
        self.asked.append(text)
        if self._error is not None:
            raise self._error
        return self._vector


@pytest.fixture
def postgres_uri(postgres_server_uri: str) -> str:
    uri = fresh_database(postgres_server_uri)
    upgrade(uri, CONNECT_TIMEOUT_S)
    return uri


@pytest.fixture
async def pool(postgres_uri: str) -> AsyncIterator[Pool]:
    pool: Pool = connection_pool(postgres_uri, max_size=2, connect_timeout_s=CONNECT_TIMEOUT_S)
    async with pool:
        version = Version("input", "1")
        async with PostgresCleanStore(pool).claim(RACE_KEY, version, NOW) as claim:
            assert claim is not None
            await claim.replace(Load(BAHRAIN, version, content_hash(BAHRAIN), NOW))
        yield pool


async def embedded(
    pool: Pool,
    rule_edition: RuleEdition,
    *chunks: RuleChunk,
    vectors: Mapping[str, Vector] = VECTORS,
) -> None:
    index = PostgresRuleIndex(pool)
    await index.replace(rule_edition, "1", chunks)
    embeddings = [
        ChunkEmbedding(chunk.number, chunk.part, chunk.content_hash, vectors[chunk.number])
        for chunk in chunks
    ]
    await index.save(rule_edition.key, MODEL, embeddings)


def search_rules(
    pool: Pool,
    questions: Questions,
    manifest: tuple[RuleEdition, ...] = MANIFEST,
    search: RulesSearch = SEARCH,
) -> SearchRules:
    return SearchRules(
        PostgresRaceFacts(pool), PostgresRuleIndex(pool), questions, manifest, search
    )


def numbers(result: object) -> list[str]:
    assert isinstance(result, Found)
    sources = [block.source for block in result.blocks]
    return [source.number for source in sources if isinstance(source, ArticleSource)]


def article(rule_edition: RuleEdition, chunk: RuleChunk, excerpt: str) -> ArticleSource:
    return ArticleSource(rule_edition, chunk.number, chunk.part, chunk.title, chunk.page, excerpt)


ASKED = {"query": "safety car deployment", "session_key": RACE_KEY}


@pytest.mark.anyio
async def test_a_race_s_rules_come_from_the_edition_in_force_that_day_best_first(
    pool: Pool,
) -> None:
    await embedded(pool, ISSUE_5, DEPLOYED, SIGNALLED, PIT_EXIT)
    await embedded(pool, ISSUE_6, DEPLOYED)
    questions = Questions()

    result = await search_rules(pool, questions).run(ASKED)

    title = "the 2024 Sporting Regulations, Issue 5 of 2024-02-28, article"
    assert result == Found(
        (
            ResultBlock(
                article(ISSUE_5, DEPLOYED, "The safety car may be brought into…"),
                f"{title} 55.3 SAFETY CAR",
                DEPLOYED.text,
            ),
            ResultBlock(
                article(ISSUE_5, SIGNALLED, SIGNALLED.text),
                f"{title} 55.4 SAFETY CAR",
                SIGNALLED.text,
            ),
        ),
        0,
    )
    assert questions.asked == ["safety car deployment"]
    assert BAHRAIN.session.date_start.date() == date(2024, 3, 2)


@pytest.mark.anyio
async def test_a_season_s_rules_come_from_its_latest_edition(pool: Pool) -> None:
    await embedded(pool, ISSUE_5, SIGNALLED)
    await embedded(pool, ISSUE_6, DEPLOYED)

    result = await search_rules(pool, Questions()).run({"query": "safety car", "season": 2024})

    assert isinstance(result, Found)
    assert [block.source for block in result.blocks] == [
        article(ISSUE_6, DEPLOYED, "The safety car may be brought into…")
    ]


@pytest.mark.anyio
async def test_the_top_k_nearest_are_kept_and_a_tie_goes_by_number(pool: Pool) -> None:
    twin = replace(DEPLOYED, number="55.10")
    await embedded(pool, ISSUE_5, DEPLOYED, twin, SIGNALLED, vectors={**VECTORS, "55.10": basis(1)})

    result = await search_rules(pool, Questions(), search=replace(SEARCH, top_k=2)).run(ASKED)

    assert numbers(result) == ["55.10", "55.3"]


@pytest.mark.anyio
async def test_no_article_passing_the_minimum_score_says_none_matches(pool: Pool) -> None:
    await embedded(pool, ISSUE_5, PIT_EXIT)

    result = await search_rules(pool, Questions()).run(ASKED)

    assert result == Empty(
        "no article of the 2024 Sporting Regulations, Issue 5 of 2024-02-28 matches the query"
    )


@pytest.mark.anyio
async def test_a_race_before_its_season_s_first_issue_has_no_edition(pool: Pool) -> None:
    result = await search_rules(pool, Questions(), manifest=(ISSUE_6, NEXT_SEASON)).run(ASKED)

    assert result == Empty(
        f"no edition of the 2024 regulations was published before session_key {RACE_KEY}"
    )


@pytest.mark.anyio
async def test_a_season_without_editions_is_not_held(pool: Pool) -> None:
    result = await search_rules(pool, Questions()).run({"query": "tyres", "season": 2023})

    assert result == Empty("the regulations of 2023 are not held")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"query": "tyres"}, "give exactly one of session_key or season"),
        (
            {"query": "tyres", "session_key": RACE_KEY, "season": 2024},
            "give exactly one of session_key or season",
        ),
        ({"query": "", "season": 2024}, "query: String should have at least 1 character"),
        ({"query": "x" * 201, "season": 2024}, "query: String should have at most 200 characters"),
        ({"query": "tyres", "session_key": 1}, "session_key 1 is not in the clean model"),
    ],
    ids=["neither", "both", "empty query", "long query", "race not loaded"],
)
@pytest.mark.anyio
async def test_an_input_the_search_cannot_place_is_rejected(
    pool: Pool, arguments: Mapping[str, object], message: str
) -> None:
    questions = Questions()

    result = await search_rules(pool, questions).run(arguments)

    assert result == Rejected(message)
    assert questions.asked == []


@pytest.mark.anyio
async def test_an_edition_in_force_never_embedded_breaks_the_answer(pool: Pool) -> None:
    await embedded(pool, ISSUE_6, DEPLOYED)

    with pytest.raises(
        EditionNotEmbeddedError,
        match=r"^edition 2024:sporting:5:1 has no embedded chunk; run make embed YEAR=2024$",
    ):
        await search_rules(pool, Questions()).run(ASKED)


@pytest.mark.anyio
async def test_a_question_voyage_cannot_embed_fails_the_tool(pool: Pool) -> None:
    await embedded(pool, ISSUE_5, DEPLOYED)
    questions = Questions(error=VoyageError("503 busy"))

    with pytest.raises(ToolFailedError, match=r"^POST /embeddings -> 503 busy$"):
        await search_rules(pool, questions).run(ASKED)


@pytest.mark.anyio
async def test_the_tool_offers_its_input_schema(pool: Pool) -> None:
    spec = search_rules(pool, Questions()).spec
    properties = spec.input_schema["properties"]

    assert spec.name == ToolName.SEARCH_RULES
    assert isinstance(properties, dict)
    assert set(properties) == {"query", "session_key", "season"}
