import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

import httpx2
import pytest
from pydantic import ValidationError
from pymongo import MongoClient

from f1_strategy.adapters.cli import main
from f1_strategy.adapters.migrate import upgrade
from f1_strategy.adapters.raw_store import COLLECTION, RULE_EDITIONS_COLLECTION
from f1_strategy.domain.openf1 import (
    Endpoint,
    JsonObject,
    Param,
    RawRequest,
    meetings_request,
    season_cutoff,
    season_sessions_request,
)
from tests.factories import DRIVERS, RACE_END, SEASON_2024, SEASON_2024_SETTLED, session_row
from tests.pdf_files import pdf_with_pages
from tests.postgres import CONNECT_TIMEOUT_S, fresh_database
from tests.samples import QUALIFYING, RACE, sample

SETTINGS = {
    "POSTGRES_URI": "postgresql://unused",
    "POSTGRES_CONNECT_TIMEOUT_S": "10",
    "OPENF1_BASE_URL": "https://openf1.test/v1",
    "OPENF1_REQUESTS_PER_SECOND": "1000",
    "OPENF1_REQUESTS_PER_MINUTE": "1000",
    "OPENF1_MAX_CONCURRENCY": "3",
    "OPENF1_MAX_ATTEMPTS": "1",
    "OPENF1_BACKOFF_BASE_S": "0.01",
    "OPENF1_TIMEOUT_S": "5",
    "FIA_MAX_ATTEMPTS": "1",
    "FIA_BACKOFF_BASE_S": "0.01",
    "FIA_TIMEOUT_S": "5",
    "SESSION_SETTLE_H": "6",
    "TELEMETRY_WINDOW_MIN": "30",
    "TRANSFORM_MAX_CONCURRENCY": "2",
    "TRANSFORM_MAX_ATTEMPTS": "2",
    "TRANSFORM_BACKOFF_BASE_S": "0.01",
    "TRANSFORM_WAITING_LIMIT_H": "192",
    "VOYAGE_API_KEY": "",
    "VOYAGE_BASE_URL": "https://voyage.test/v1",
    "VOYAGE_REQUESTS_PER_MINUTE": "1000",
    "VOYAGE_MAX_ATTEMPTS": "1",
    "VOYAGE_BACKOFF_BASE_S": "0.01",
    "VOYAGE_TIMEOUT_S": "5",
    "EMBEDDING_MODEL": "voyage-4",
    "EMBEDDING_DIMENSION": "1024",
    "EMBEDDING_BATCH_SIZE": "2",
}
NO_RESULTS = {"detail": "No results found."}
SEASON_REQUESTS = 2 + 11 + 10
TELEMETRY_REQUESTS = 2 + 2 * 2 * 4


def openf1(request: httpx2.Request) -> httpx2.Response:
    endpoint = request.url.path.removeprefix("/v1/")
    params = dict(request.url.params)
    if endpoint == "sessions" and params.get("year") == "2024":
        return httpx2.Response(200, json=SEASON_2024)
    if endpoint == "sessions" and params.get("session_name") == "Race":
        return httpx2.Response(200, json=[session_row(9472, "Race")])
    if endpoint == "sessions" and params == {"session_key": "9472"}:
        return httpx2.Response(200, json=[session_row(9472, "Race")])
    if endpoint == "drivers":
        return httpx2.Response(200, json=DRIVERS)
    if endpoint == "laps" and params["session_key"] == "9468":
        return httpx2.Response(422, json={"detail": "too much data"})
    return httpx2.Response(404, json=NO_RESULTS)


def run(argv: list[str], clock: datetime = SEASON_2024_SETTLED) -> int:
    return main(argv, transport=httpx2.MockTransport(openf1), clock=lambda: clock)


@pytest.fixture
def database(mongo_uri: str, monkeypatch: pytest.MonkeyPatch) -> str:
    name = f"cli_{uuid4().hex}"
    for variable, value in {**SETTINGS, "MONGO_URI": mongo_uri, "MONGO_DATABASE": name}.items():
        monkeypatch.setenv(variable, value)
    return name


def stored_keys(mongo_uri: str, database: str) -> set[str]:
    with MongoClient[dict[str, object]](mongo_uri) as client:
        return {str(document["_id"]) for document in client[database][COLLECTION].find({}, {})}


def test_season_ingests_the_chosen_session_type_then_resumes_with_nothing_to_fetch(
    mongo_uri: str, database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_codes = [
        run(["season", "--year", "2024", "--session-type", "Race"]),
        run(["season", "--year", "2024", "--session-type", "Race"]),
    ]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out.splitlines() == [
        "ingested 1 sessions: 13 requests, 13 fetched, 0 already stored, 0 deleted",
        "ingested 1 sessions: 13 requests, 0 fetched, 13 already stored, 0 deleted",
    ]
    assert len(stored_keys(mongo_uri, database)) == 2 + 11


def test_season_fails_with_one_line_naming_the_request_and_keeps_what_was_stored(
    mongo_uri: str, database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run(["season", "--year", "2024"])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.out == ""
    assert output.err == (
        'ingestion failed: GET /laps?session_key=9468 -> 422 {"detail":"too much data"}\n'
    )
    stored = stored_keys(mongo_uri, database)
    assert "laps?session_key=9468" not in stored
    assert {
        "meetings?date_start<2025-01-01T00%3A00%3A00%2B00%3A00&year=2024",
        "sessions?date_end<2025-01-01T00%3A00%3A00%2B00%3A00&year=2024",
    } <= stored
    assert len(stored) < SEASON_REQUESTS


@pytest.mark.usefixtures("database")
def test_telemetry_of_a_session_that_has_not_settled_exits_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run(["telemetry", "--session-key", "9472"], clock=RACE_END)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "ingestion failed: session 9472 ends at 2024-03-02T17:00:00+00:00; "
        "it can be ingested from 2024-03-02T23:00:00+00:00\n"
    )


def test_the_default_clock_cuts_the_current_season_at_the_settle_time(
    mongo_uri: str, database: str
) -> None:
    current_year = datetime.now(UTC).year

    exit_code = main(
        ["season", "--year", str(current_year)], transport=httpx2.MockTransport(openf1)
    )

    index_keys = [key for key in stored_keys(mongo_uri, database) if key.startswith("sessions?")]
    assert exit_code == 0
    assert len(index_keys) == 1
    cutoff = datetime.fromisoformat(unquote(index_keys[0].split("date_end<")[1].split("&")[0]))
    expected = datetime.now(UTC) - timedelta(hours=6)
    assert timedelta(0) <= expected - cutoff < timedelta(hours=1)


def test_telemetry_ingests_one_session(
    mongo_uri: str, database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run(["telemetry", "--session-key", "9472"])

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f"ingested 1 sessions: {TELEMETRY_REQUESTS} requests, "
        f"{TELEMETRY_REQUESTS} fetched, 0 already stored, 0 deleted\n"
    )
    assert len(stored_keys(mongo_uri, database)) == TELEMETRY_REQUESTS


def test_telemetry_without_a_session_ingests_the_latest_grand_prix(
    mongo_uri: str, database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run(["telemetry"])

    stored = stored_keys(mongo_uri, database)
    assert exit_code == 0
    assert capsys.readouterr().out == (
        f"ingested 1 sessions: {TELEMETRY_REQUESTS} requests, "
        f"{TELEMETRY_REQUESTS} fetched, 0 already stored, 0 deleted\n"
    )
    assert "sessions?date_end<2025-01-31T18%3A00%3A00%2B00%3A00&session_name=Race" in stored
    assert sum(key.startswith("car_data?") and "session_key=9472" in key for key in stored) == 8


@pytest.mark.usefixtures("database")
def test_missing_configuration_fails_before_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MONGO_URI")

    with pytest.raises(ValidationError, match="mongo_uri"):
        run(["season", "--year", "2024"])


@pytest.mark.usefixtures("database")
def test_an_unknown_session_type_is_rejected_by_the_parser() -> None:
    with pytest.raises(SystemExit) as exit_info:
        run(["season", "--year", "2024", "--session-type", "Sprint"])

    assert exit_info.value.code == 2


SETTLE = timedelta(hours=6)
CUTOFF_2024 = season_cutoff(2024, SEASON_2024_SETTLED, SETTLE)
FETCHED_AT = datetime(2024, 3, 3, tzinfo=UTC)


@pytest.fixture
def clean_database(database: str, postgres_server_uri: str, monkeypatch: pytest.MonkeyPatch) -> str:
    postgres_uri = fresh_database(postgres_server_uri)
    upgrade(postgres_uri, CONNECT_TIMEOUT_S)
    monkeypatch.setenv("POSTGRES_URI", postgres_uri)
    return database


def store_raw(
    mongo_uri: str,
    database: str,
    *,
    broken_lap: bool = False,
    unknown_safety_car: bool = False,
    absent_driver_pit: bool = False,
) -> None:
    """The raw store after ingesting 2024, holding the two sampled Bahrain sessions."""
    race, qualifying = sample(RACE), sample(QUALIFYING)
    if absent_driver_pit:
        race.rows[Endpoint.PIT].append({**race.rows[Endpoint.PIT][0], "driver_number": 236})
    if broken_lap:
        race.rows[Endpoint.LAPS][0]["lap_number"] = "1"
    if unknown_safety_car:
        message = {**race.rows[Endpoint.RACE_CONTROL][0], "category": "SafetyCar"}
        race.rows[Endpoint.RACE_CONTROL][0] = {**message, "message": "SAFETY CAR STAYING OUT"}
    documents: list[tuple[RawRequest, list[JsonObject]]] = [
        (season_sessions_request(2024, CUTOFF_2024), [race.session, qualifying.session]),
        (meetings_request(2024, CUTOFF_2024), [race.meeting]),
    ]
    for key, data in ((int(RACE), race), (int(QUALIFYING), qualifying)):
        for endpoint, rows in data.rows.items():
            documents.append((RawRequest.of(endpoint, {Param.SESSION_KEY: key}), rows))
    with MongoClient[dict[str, object]](mongo_uri) as client:
        client[database][COLLECTION].insert_many(
            {"_id": request.key, "rows": rows, "fetched_at": FETCHED_AT}
            for request, rows in documents
        )


def test_transform_loads_the_ingested_season_then_finds_nothing_to_do(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database)

    exit_codes = [run(["transform", "--year", "2024"]), run(["transform", "--year", "2024"])]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out.splitlines() == [
        "transformed 2 sessions: 2 loaded, 0 unchanged, 0 waiting_raw, 0 waiting_overdue, "
        "0 still_failing, 0 failed, 0 busy",
        "transformed 2 sessions: 0 loaded, 2 unchanged, 0 waiting_raw, 0 waiting_overdue, "
        "0 still_failing, 0 failed, 0 busy",
    ]


def test_transform_names_the_rows_it_dropped_of_drivers_who_did_not_take_part(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database, absent_driver_pit=True)

    exit_code = run(["transform", "--year", "2024", "--session-type", "Race"])

    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == [
        "transformed 1 sessions: 1 loaded, 0 unchanged, 0 waiting_raw, 0 waiting_overdue, "
        "0 still_failing, 0 failed, 0 busy",
        "session 9472 dropped 1 row of pit for driver 236, who is not in the session's drivers",
    ]


def test_transform_exits_1_naming_each_failed_session(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database, broken_lap=True)

    exit_code = run(["transform", "--year", "2024", "--session-type", "Race"])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.out == (
        "transformed 1 sessions: 0 loaded, 0 unchanged, 0 waiting_raw, 0 waiting_overdue, "
        "0 still_failing, 1 failed, 0 busy\n"
    )
    assert output.err == (
        "session 9472 failed: laps?session_key=9472: laps row 0: "
        "lap_number must be an integer, got '1'\n"
    )


def delete_document(mongo_uri: str, database: str, request: RawRequest) -> None:
    with MongoClient[dict[str, object]](mongo_uri) as client:
        client[database][COLLECTION].delete_one({"_id": request.key})


def move_season_index(mongo_uri: str, database: str, cutoff: datetime) -> None:
    """Store the season index and calendar as an ingest that ran in the season reads them."""
    moves = (
        (season_sessions_request(2024, CUTOFF_2024), season_sessions_request(2024, cutoff)),
        (meetings_request(2024, CUTOFF_2024), meetings_request(2024, cutoff)),
    )
    with MongoClient[dict[str, object]](mongo_uri) as client:
        collection = client[database][COLLECTION]
        for old, new in moves:
            document = collection.find_one_and_delete({"_id": old.key})
            assert document is not None
            collection.insert_one({**document, "_id": new.key})


def test_transform_names_each_session_waiting_for_raw_data_past_the_limit(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database)
    delete_document(
        mongo_uri, clean_database, RawRequest.of(Endpoint.WEATHER, {Param.SESSION_KEY: int(RACE)})
    )
    race = ["transform", "--year", "2024", "--session-type", "Race"]

    exit_codes = [run(race), run(race, clock=SEASON_2024_SETTLED + timedelta(hours=193))]

    output = capsys.readouterr()
    assert exit_codes == [0, 0]
    assert output.out.splitlines() == [
        "transformed 1 sessions: 0 loaded, 0 unchanged, 1 waiting_raw, 0 waiting_overdue, "
        "0 still_failing, 0 failed, 0 busy",
        "transformed 1 sessions: 0 loaded, 0 unchanged, 0 waiting_raw, 1 waiting_overdue, "
        "0 still_failing, 0 failed, 0 busy",
    ]
    assert output.err == (
        "session 9472 has waited for its raw data since 2025-02-01T00:00:00+00:00, "
        "longer than the limit of 192 hours\n"
    )


IN_SEASON = datetime(2024, 3, 3, 12, 30, tzinfo=UTC)
NEXT_HOUR = IN_SEASON + timedelta(hours=1)


def test_a_transform_in_a_later_hour_reads_the_season_its_ingest_read_as_of_the_same_instant(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database)
    move_season_index(mongo_uri, clean_database, season_cutoff(2024, IN_SEASON, SETTLE))

    exit_codes = [
        run(["transform", "--year", "2024"], clock=NEXT_HOUR),
        run(["transform", "--year", "2024", "--as-of", IN_SEASON.isoformat()], clock=NEXT_HOUR),
    ]

    output = capsys.readouterr()
    assert exit_codes == [1, 0]
    assert output.err.startswith("transform failed: sessions?date_end<2024-03-03T07%3A00")
    assert output.out == (
        "transformed 2 sessions: 2 loaded, 0 unchanged, 0 waiting_raw, 0 waiting_overdue, "
        "0 still_failing, 0 failed, 0 busy\n"
    )


@pytest.mark.usefixtures("database")
def test_an_as_of_later_than_the_clock_exits_1_before_any_request(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run(["season", "--year", "2024", "--as-of", NEXT_HOUR.isoformat()], clock=IN_SEASON)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "ingestion failed: --as-of 2024-03-03T13:30:00+00:00 is later than "
        "2024-03-03T12:30:00+00:00\n"
    )


@pytest.mark.usefixtures("database")
def test_an_as_of_without_an_offset_is_rejected_by_the_parser() -> None:
    with pytest.raises(SystemExit) as exit_info:
        run(["season", "--year", "2024", "--as-of", "2024-03-03T12:30:00"])

    assert exit_info.value.code == 2


def test_an_as_of_in_another_offset_reads_as_the_same_utc_instant(
    mongo_uri: str, database: str
) -> None:
    exit_code = run(
        ["season", "--year", "2024", "--session-type", "Race", "--as-of", "2024-03-03T07:30-05:00"],
        clock=NEXT_HOUR,
    )

    assert exit_code == 0
    assert "sessions?date_end<2024-03-03T06%3A00%3A00%2B00%3A00&year=2024" in stored_keys(
        mongo_uri, database
    )


@pytest.mark.usefixtures("database")
def test_season_in_progress_prints_the_season_of_the_latest_settled_grand_prix(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run(["season-in-progress", "--as-of", SEASON_2024_SETTLED.isoformat()])

    assert exit_code == 0
    assert capsys.readouterr().out == "2024\n"


@pytest.mark.usefixtures("database")
def test_season_in_progress_before_any_grand_prix_settled_exits_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run(["season-in-progress"], clock=RACE_END)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "season lookup failed: no Grand Prix settled before 2024-03-02T11:00:00+00:00\n"
    )


@pytest.mark.usefixtures("clean_database")
def test_transform_of_a_season_not_ingested_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = run(["transform", "--year", "2024"])

    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"transform failed: {season_sessions_request(2024, CUTOFF_2024).key} is not stored; "
        "ingest the season with the same clock first\n"
    )


def test_calibrate_fits_the_transformed_races_then_finds_nothing_to_do(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database)
    run(["transform", "--year", "2024"])
    capsys.readouterr()

    exit_codes = [run(["calibrate", "--year", "2024"]), run(["calibrate", "--year", "2024"])]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out.splitlines() == [
        "calibrated 1 races: 0 calibrated, 1 not_calibrated, 0 unchanged, 0 still_failing, "
        "0 failed, 0 gone",
        "calibrated 1 races: 0 calibrated, 0 not_calibrated, 1 unchanged, 0 still_failing, "
        "0 failed, 0 gone",
    ]


def test_calibrate_without_a_year_sweeps_every_loaded_season(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database)
    run(["transform", "--year", "2024"])
    capsys.readouterr()

    exit_codes = [run(["calibrate"]), run(["calibrate"])]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out.splitlines() == [
        "2024: calibrated 1 races: 0 calibrated, 1 not_calibrated, 0 unchanged, 0 still_failing, "
        "0 failed, 0 gone",
        "2024: calibrated 1 races: 0 calibrated, 0 not_calibrated, 1 unchanged, 0 still_failing, "
        "0 failed, 0 gone",
    ]


@pytest.mark.usefixtures("clean_database")
def test_calibrate_without_a_year_on_an_empty_clean_model_does_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run(["calibrate"])

    assert exit_code == 0
    assert capsys.readouterr().out == "no season holds a loaded Grand Prix\n"


def test_calibrate_without_a_year_exits_1_naming_each_failed_race(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database, unknown_safety_car=True)
    run(["transform", "--year", "2024"])
    capsys.readouterr()

    exit_code = run(["calibrate"])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.out == (
        "2024: calibrated 1 races: 0 calibrated, 0 not_calibrated, 0 unchanged, 0 still_failing, "
        "1 failed, 0 gone\n"
    )
    assert output.err == (
        "race 9472 failed: race_control seq 0: safety car message 'SAFETY CAR STAYING OUT'\n"
    )


@pytest.mark.usefixtures("clean_database")
def test_calibrate_of_a_season_not_transformed_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = run(["calibrate", "--year", "2024"])

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "calibration failed: no race of 2024 is in the clean model; run the transform first\n"
    )


def test_calibrate_exits_1_naming_each_failed_race(
    mongo_uri: str, clean_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    store_raw(mongo_uri, clean_database, unknown_safety_car=True)
    run(["transform", "--year", "2024"])
    capsys.readouterr()

    exit_code = run(["calibrate", "--year", "2024"])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.out == (
        "calibrated 1 races: 0 calibrated, 0 not_calibrated, 0 unchanged, 0 still_failing, "
        "1 failed, 0 gone\n"
    )
    assert output.err == (
        "race 9472 failed: race_control seq 0: safety car message 'SAFETY CAR STAYING OUT'\n"
    )


RULES_PDFS = {
    "https://www.fia.com/sites/default/files/2024_issue_1.pdf": b"%PDF issue 1",
    "https://www.fia.com/sites/default/files/2024_issue_2.pdf": b"%PDF issue 2",
}


def fia(request: httpx2.Request) -> httpx2.Response:
    content = RULES_PDFS.get(str(request.url))
    if content is None:
        return httpx2.Response(404, text="Page not found")
    return httpx2.Response(200, content=content)


def rules_manifest(tmp_path: Path, pdfs: dict[str, bytes]) -> str:
    entries = [
        {
            "season": 2024,
            "document": "sporting",
            "issue": issue,
            "revision": 1,
            "issue_date": f"2023-10-0{issue}",
            "url": url,
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        for issue, (url, content) in enumerate(pdfs.items(), start=1)
    ]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return str(path)


def run_rules(argv: list[str]) -> int:
    return main(argv, transport=httpx2.MockTransport(fia), clock=lambda: SEASON_2024_SETTLED)


def test_rules_stores_each_edition_of_the_season_then_resumes_with_nothing_to_fetch(
    mongo_uri: str, database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["rules", "--year", "2024", "--manifest", rules_manifest(tmp_path, RULES_PDFS)]

    exit_codes = [run_rules(argv), run_rules(argv)]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out.splitlines() == [
        "ingested 2 editions of the 2024 regulations: 2 fetched, 0 already stored",
        "ingested 2 editions of the 2024 regulations: 0 fetched, 2 already stored",
    ]
    with MongoClient[dict[str, object]](mongo_uri) as client:
        stored = client[database][RULE_EDITIONS_COLLECTION].find({}, {"content": 1})
        assert {str(document["_id"]): document["content"] for document in stored} == {
            "2024:sporting:1:1": b"%PDF issue 1",
            "2024:sporting:2:1": b"%PDF issue 2",
        }


@pytest.mark.usefixtures("database")
def test_rules_exits_1_naming_an_edition_whose_hash_differs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url = "https://www.fia.com/sites/default/files/2024_issue_1.pdf"
    manifest = rules_manifest(tmp_path, {url: b"%PDF as listed"})

    exit_code = run_rules(["rules", "--year", "2024", "--manifest", manifest])

    expected_sha256 = hashlib.sha256(b"%PDF as listed").hexdigest()
    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"rules ingestion failed: edition 2024:sporting:1:1 downloaded from {url} "
        f"does not match the manifest's sha256 {expected_sha256}\n"
    )


@pytest.mark.usefixtures("database")
def test_rules_exits_1_when_the_fia_does_not_serve_an_edition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url = "https://www.fia.com/sites/default/files/moved.pdf"
    manifest = rules_manifest(tmp_path, {url: b"%PDF"})

    exit_code = run_rules(["rules", "--year", "2024", "--manifest", manifest])

    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"rules ingestion failed: GET {url} for edition 2024:sporting:1:1 -> 404 Page not found\n"
    )


@pytest.mark.usefixtures("database")
def test_rules_of_a_season_the_committed_manifest_does_not_list_exits_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run_rules(["rules", "--year", "2022"])

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "rules ingestion failed: the rules manifest lists no edition of 2022\n"
    )


EDITION_URL = "https://www.fia.com/sites/default/files/2024_issue_1.pdf"
EDITION_PDF = pdf_with_pages(
    (
        "2024 Formula 1 Sporting Regulations",
        "(c)2024 FIA Issue 1",
        "1) SAFETY CAR",
        "1.1 The safety car will be used to neutralise a race.",
        "1.2 It will be driven by an experienced circuit driver.",
        "1.3 It will carry the FIA logo.",
    ),
)
DIMENSION = 1024


class Voyage:
    """Embeds each text as a unit vector; the FIA serves the one edition."""

    def __init__(self, status: int = 200) -> None:
        self.authorizations: list[str] = []
        self.batches: list[list[str]] = []
        self._status = status

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host != "voyage.test":
            return httpx2.Response(200, content=EDITION_PDF)
        self.authorizations.append(request.headers["authorization"])
        if self._status != 200:
            return httpx2.Response(self._status, json={"detail": "Invalid authentication."})
        body = json.loads(request.content)
        self.batches.append(body["input"])
        data = [
            {"object": "embedding", "embedding": unit(index), "index": index}
            for index in range(len(body["input"]))
        ]
        return httpx2.Response(200, json={"object": "list", "data": data, "model": body["model"]})


def unit(position: int) -> list[float]:
    return [1.0 if index == position else 0.0 for index in range(DIMENSION)]


def run_embed(argv: list[str], voyage: Voyage) -> int:
    return main(argv, transport=httpx2.MockTransport(voyage), clock=lambda: SEASON_2024_SETTLED)


@pytest.fixture
def ingested_edition(tmp_path: Path) -> str:
    """The edition stored by `rules`; tests that use it also ask for `clean_database`."""
    manifest = rules_manifest(tmp_path, {EDITION_URL: EDITION_PDF})
    assert run_embed(["rules", "--year", "2024", "--manifest", manifest], Voyage()) == 0
    return manifest


@pytest.mark.usefixtures("clean_database")
def test_embed_splits_and_embeds_the_season_then_finds_nothing_to_do(
    ingested_edition: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-test")
    voyage = Voyage()
    capsys.readouterr()
    argv = ["embed", "--year", "2024", "--manifest", ingested_edition]

    exit_codes = [run_embed(argv, voyage), run_embed(argv, voyage)]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out.splitlines() == [
        "embedded 1 editions of the 2024 regulations: 1 split, 3 chunks embedded",
        "embedded 1 editions of the 2024 regulations: 0 split, 0 chunks embedded",
    ]
    assert voyage.authorizations == ["Bearer pa-test", "Bearer pa-test"]
    assert voyage.batches == [
        [
            "SAFETY CAR\nThe safety car will be used to neutralise a race.",
            "SAFETY CAR\nIt will be driven by an experienced circuit driver.",
        ],
        ["SAFETY CAR\nIt will carry the FIA logo."],
    ]


@pytest.mark.usefixtures("clean_database")
def test_embed_without_a_voyage_key_exits_1_before_any_request(
    ingested_edition: str, capsys: pytest.CaptureFixture[str]
) -> None:
    voyage = Voyage()
    capsys.readouterr()

    exit_code = run_embed(["embed", "--year", "2024", "--manifest", ingested_edition], voyage)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "embedding failed: VOYAGE_API_KEY is required to embed the regulations\n"
    )
    assert voyage.authorizations == []


@pytest.mark.usefixtures("clean_database")
def test_embed_exits_1_naming_voyage_s_refusal(
    ingested_edition: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-revoked")
    capsys.readouterr()

    exit_code = run_embed(
        ["embed", "--year", "2024", "--manifest", ingested_edition], Voyage(status=401)
    )

    assert exit_code == 1
    assert capsys.readouterr().err == (
        'embedding failed: POST /embeddings -> 401 {"detail":"Invalid authentication."}\n'
    )


@pytest.mark.usefixtures("clean_database")
def test_embed_of_an_edition_not_ingested_exits_1_naming_the_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-test")
    manifest = rules_manifest(tmp_path, {EDITION_URL: EDITION_PDF})

    exit_code = run_embed(["embed", "--year", "2024", "--manifest", manifest], Voyage())

    assert exit_code == 1
    assert capsys.readouterr().err == (
        "embedding failed: edition 2024:sporting:1:1 is not stored; run make ingest-rules first\n"
    )
