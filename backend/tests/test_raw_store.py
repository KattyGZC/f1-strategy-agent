from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from pymongo import AsyncMongoClient

from f1_strategy.adapters.raw_store import (
    COLLECTION,
    ENDPOINT_SESSION_INDEX,
    RULE_EDITIONS_COLLECTION,
    MongoDocument,
    MongoRawStore,
    MongoRuleEditionStore,
)
from f1_strategy.domain.openf1 import (
    Endpoint,
    JsonObject,
    Param,
    RawRequest,
    RawResponse,
    meetings_request,
)
from f1_strategy.domain.rules import RuleEdition, RulesDocument

FETCHED_AT = datetime(2026, 10, 26, 12, tzinfo=UTC)
LAPS = RawRequest.of(Endpoint.LAPS, {Param.SESSION_KEY: 9472})
MEETINGS = meetings_request(2024, datetime(2025, 1, 1, tzinfo=UTC))
ROWS: list[JsonObject] = [
    {"lap_number": 1, "lap_duration": 100.537, "segments_sector_1": [None, 2048]}
]


@pytest.fixture
async def mongo(mongo_uri: str) -> AsyncIterator[AsyncMongoClient[MongoDocument]]:
    client: AsyncMongoClient[MongoDocument] = AsyncMongoClient(mongo_uri, tz_aware=True)
    async with client:
        yield client


@pytest.fixture
def database() -> str:
    return f"raw_{uuid4().hex}"


@pytest.mark.anyio
async def test_a_stored_response_is_found_with_its_rows(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)

    await store.put(RawResponse(LAPS, ROWS, FETCHED_AT))

    assert await store.contains(LAPS)
    assert await store.rows(LAPS) == ROWS


@pytest.mark.anyio
async def test_the_document_is_keyed_by_the_request_and_keeps_its_provenance(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    await MongoRawStore(mongo, database).put(RawResponse(LAPS, ROWS, FETCHED_AT))

    document = await mongo[database][COLLECTION].find_one({"_id": LAPS.key})

    assert document == {
        "_id": "laps?session_key=9472",
        "endpoint": "laps",
        "params": {"session_key": 9472},
        "session_key": 9472,
        "rows": ROWS,
        "fetched_at": FETCHED_AT,
    }


@pytest.mark.anyio
async def test_a_request_without_a_session_is_stored_with_a_null_session_key(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    await MongoRawStore(mongo, database).put(RawResponse(MEETINGS, [], FETCHED_AT))

    document = await mongo[database][COLLECTION].find_one({"_id": MEETINGS.key})

    assert document is not None
    assert document["session_key"] is None
    assert document["rows"] == []


@pytest.mark.anyio
async def test_an_unknown_request_is_absent(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)

    assert not await store.contains(LAPS)
    assert await store.rows(LAPS) is None


@pytest.mark.anyio
async def test_an_empty_response_is_stored_and_distinct_from_absent(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)

    await store.put(RawResponse(LAPS, [], FETCHED_AT))

    assert await store.contains(LAPS)
    assert await store.rows(LAPS) == []


@pytest.mark.anyio
async def test_a_second_write_of_the_same_request_is_ignored_and_never_overwrites(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)
    await store.put(RawResponse(LAPS, ROWS, FETCHED_AT))

    await store.put(RawResponse(LAPS, [{"lap_number": 99}], datetime(2027, 1, 1, tzinfo=UTC)))

    assert await store.rows(LAPS) == ROWS
    assert await mongo[database][COLLECTION].count_documents({}) == 1


@pytest.mark.anyio
async def test_stored_rows_that_are_not_objects_fail_loud(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    await mongo[database][COLLECTION].insert_one({"_id": LAPS.key, "rows": ["lap"]})

    with pytest.raises(TypeError, match=r"stored rows of laps\?session_key=9472"):
        await MongoRawStore(mongo, database).rows(LAPS)


def telemetry(endpoint: Endpoint, session_key: int) -> RawRequest:
    return RawRequest.of(endpoint, {Param.SESSION_KEY: session_key, Param.DRIVER_NUMBER: 1})


@pytest.mark.anyio
async def test_deleting_telemetry_keeps_the_given_session_and_every_other_endpoint(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)
    kept = [
        telemetry(Endpoint.CAR_DATA, 11396),
        telemetry(Endpoint.LOCATION, 11396),
        LAPS,
        MEETINGS,
    ]
    deleted = [telemetry(Endpoint.CAR_DATA, 9472), telemetry(Endpoint.LOCATION, 9472)]
    for request in kept + deleted:
        await store.put(RawResponse(request, [], FETCHED_AT))

    deleted_count = await store.delete_telemetry_except(11396)

    assert deleted_count == len(deleted)
    remaining = await mongo[database][COLLECTION].distinct("_id")
    assert sorted(remaining) == sorted(request.key for request in kept)


@pytest.mark.anyio
async def test_the_endpoint_and_session_index_is_created_once(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)

    await store.ensure_indexes()
    await store.ensure_indexes()

    indexes = await mongo[database][COLLECTION].index_information()
    assert indexes[ENDPOINT_SESSION_INDEX]["key"] == [("endpoint", 1), ("session_key", 1)]
    assert sorted(indexes) == ["_id_", ENDPOINT_SESSION_INDEX]


@pytest.mark.anyio
async def test_fetched_at_reads_the_stamp_of_each_stored_request_only(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRawStore(mongo, database)
    await store.put(RawResponse(LAPS, ROWS, FETCHED_AT))
    await store.put(RawResponse(MEETINGS, [], datetime(2026, 10, 27, tzinfo=UTC)))
    missing = RawRequest.of(Endpoint.PIT, {Param.SESSION_KEY: 9472})

    stamps = await store.fetched_at([LAPS, MEETINGS, missing])

    assert stamps == {LAPS.key: FETCHED_AT, MEETINGS.key: datetime(2026, 10, 27, tzinfo=UTC)}


@pytest.mark.anyio
async def test_fetched_at_refuses_a_naive_stamp(mongo_uri: str, database: str) -> None:
    naive: AsyncMongoClient[MongoDocument] = AsyncMongoClient(mongo_uri)
    async with naive:
        store = MongoRawStore(naive, database)
        await store.put(RawResponse(LAPS, ROWS, FETCHED_AT))

        with pytest.raises(TypeError, match="fetched_at of laps"):
            await store.fetched_at([LAPS])


RULES_PDF = b"%PDF-1.7 \x00\xff synthetic"
RULE_EDITION = RuleEdition(
    season=2024,
    document=RulesDocument.SPORTING,
    issue=6,
    revision=2,
    issue_date=date(2024, 4, 30),
    url="https://www.fia.com/sites/default/files/issue_6_v2.pdf",
    sha256="c" * 64,
)


@pytest.mark.anyio
async def test_an_edition_is_stored_with_its_bytes_as_received_and_its_provenance(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRuleEditionStore(mongo, database)

    await store.put(RULE_EDITION, RULES_PDF, FETCHED_AT)

    assert await store.contains(RULE_EDITION)
    assert await mongo[database][RULE_EDITIONS_COLLECTION].find_one({}) == {
        "_id": "2024:sporting:6:2",
        "season": 2024,
        "document": "sporting",
        "issue": 6,
        "revision": 2,
        "issue_date": "2024-04-30",
        "url": "https://www.fia.com/sites/default/files/issue_6_v2.pdf",
        "sha256": "c" * 64,
        "content": RULES_PDF,
        "fetched_at": FETCHED_AT,
    }


@pytest.mark.anyio
async def test_an_edition_not_stored_is_not_contained(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRuleEditionStore(mongo, database)
    await store.put(RULE_EDITION, RULES_PDF, FETCHED_AT)

    assert not await store.contains(replace(RULE_EDITION, revision=1))


@pytest.mark.anyio
async def test_an_edition_stored_twice_keeps_the_first_bytes(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRuleEditionStore(mongo, database)

    await store.put(RULE_EDITION, RULES_PDF, FETCHED_AT)
    await store.put(RULE_EDITION, b"other", FETCHED_AT)

    documents = await mongo[database][RULE_EDITIONS_COLLECTION].find({}, {"content": 1}).to_list()
    assert documents == [{"_id": "2024:sporting:6:2", "content": RULES_PDF}]


@pytest.mark.anyio
async def test_the_content_of_an_edition_is_its_bytes_as_received(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    store = MongoRuleEditionStore(mongo, database)
    await store.put(RULE_EDITION, RULES_PDF, FETCHED_AT)

    assert await store.content(RULE_EDITION) == RULES_PDF
    assert await store.content(replace(RULE_EDITION, revision=1)) is None


@pytest.mark.anyio
async def test_content_that_is_not_bytes_fails_loud(
    mongo: AsyncMongoClient[MongoDocument], database: str
) -> None:
    await mongo[database][RULE_EDITIONS_COLLECTION].insert_one(
        {"_id": RULE_EDITION.key, "content": "text"}
    )

    with pytest.raises(TypeError, match=r"^stored content of edition 2024:sporting:6:2 is not"):
        await MongoRuleEditionStore(mongo, database).content(RULE_EDITION)
