from collections.abc import AsyncIterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg import errors

from f1_strategy.adapters.assistant_suggestions import SuggestionId
from f1_strategy.adapters.assistant_tools import (
    DeclineQuestion,
    DriverStrategy,
    FindRaces,
    LapTimes,
    RaceControlMessages,
    RaceResults,
    RaceWeather,
    SimulateStrategiesTool,
)
from f1_strategy.adapters.clean_store import (
    Pool,
    PostgresCalibratedRaces,
    PostgresCalibrationStore,
    PostgresCleanStore,
    PostgresRaceFacts,
    connection_pool,
    read_only,
)
from f1_strategy.adapters.migrate import upgrade
from f1_strategy.adapters.result_text import row_text, row_title
from f1_strategy.application.assistant import (
    Declined,
    Empty,
    Found,
    Rejected,
    ResultBlock,
    ToolFailedError,
)
from f1_strategy.application.calibration import Fingerprint
from f1_strategy.application.simulation import SimulateStrategies
from f1_strategy.application.transform import Load, Version
from f1_strategy.domain.assistant import (
    DeclineReason,
    RowKey,
    RowSource,
    RowTable,
    RowValue,
    SimulationSource,
    ToolName,
)
from f1_strategy.domain.clean import (
    CleanRow,
    CleanSession,
    Compound,
    Lap,
    Pit,
    RaceControl,
    SessionResult,
    StartingGrid,
    Weather,
    clean_session,
    content_hash,
)
from f1_strategy.domain.lap_time_model import CALIBRATION_VERSION, Calibration
from f1_strategy.domain.openf1 import SessionName
from f1_strategy.domain.strategy import Rejected as StrategyRejected
from f1_strategy.domain.strategy import (
    StrategyRejection,
    StrategyStint,
    not_modelled,
    simulate,
)
from tests.postgres import CONNECT_TIMEOUT_S, fresh_database
from tests.samples import QUALIFYING, RACE, sample
from tests.simulated_race import CALIBRATION, HARD_ONLY, SOFT_THEN_HARD

NOW = datetime(2026, 11, 25, 12, tzinfo=UTC)
RACE_KEY = int(RACE)
BAHRAIN = clean_session(sample(RACE).raw())
BAHRAIN_QUALIFYING = clean_session(sample(QUALIFYING).raw())
QUALIFYING_KEY = int(QUALIFYING)
MAX_ROWS = 60
DRIVERS: dict[int, dict[str, RowValue]] = {
    1: {"name_acronym": "VER", "full_name": "Max VERSTAPPEN", "team_name": "Red Bull Racing"},
    11: {"name_acronym": "PER", "full_name": "Sergio PEREZ", "team_name": "Red Bull Racing"},
    16: {"name_acronym": "LEC", "full_name": "Charles LECLERC", "team_name": "Ferrari"},
    55: {"name_acronym": "SAI", "full_name": "Carlos SAINZ", "team_name": "Ferrari"},
}


def as_session(session: CleanSession, session_key: int, after: timedelta) -> CleanSession:
    """The same session under another key of its weekend, later by `after`."""

    def moved[T: CleanRow](rows: tuple[T, ...]) -> tuple[T, ...]:
        return tuple(replace(row, session_key=session_key) for row in rows)

    race = replace(
        session.session,
        session_key=session_key,
        date_start=session.session.date_start + after,
        date_end=session.session.date_end + after,
    )
    return replace(
        session,
        session=race,
        drivers=moved(session.drivers),
        laps=moved(session.laps),
        stints=moved(session.stints),
        pits=moved(session.pits),
        intervals=moved(session.intervals),
        positions=moved(session.positions),
        race_control=moved(session.race_control),
        weather=moved(session.weather),
        results=moved(session.results),
        qualifying_phases=moved(session.qualifying_phases),
        starting_grid=moved(session.starting_grid),
        overtakes=moved(session.overtakes),
        team_radio=moved(session.team_radio),
    )


def a_week_later(session: CleanSession, session_key: int, weeks: int) -> CleanSession:
    """The same race on a weekend of its own, `weeks` later."""
    moved = as_session(session, session_key, timedelta(days=7 * weeks))
    meeting_key = session.meeting.meeting_key + weeks
    return replace(
        moved,
        meeting=replace(moved.meeting, meeting_key=meeting_key),
        session=replace(moved.session, meeting_key=meeting_key),
    )


@pytest.fixture
def postgres_uri(postgres_server_uri: str) -> str:
    uri = fresh_database(postgres_server_uri)
    upgrade(uri, CONNECT_TIMEOUT_S)
    return uri


@pytest.fixture
async def pool(postgres_uri: str) -> AsyncIterator[Pool]:
    pool: Pool = connection_pool(postgres_uri, max_size=2, connect_timeout_s=CONNECT_TIMEOUT_S)
    async with pool:
        yield pool


async def load(pool: Pool, session: CleanSession) -> None:
    version = Version("input", "1")
    async with PostgresCleanStore(pool).claim(session.session.session_key, version, NOW) as claim:
        assert claim is not None
        await claim.replace(Load(session, version, content_hash(session), NOW))


@pytest.fixture
async def facts(pool: Pool) -> PostgresRaceFacts:
    await load(pool, BAHRAIN)
    await load(pool, BAHRAIN_QUALIFYING)
    return PostgresRaceFacts(pool)


def session_row(session_key: int, date_start: datetime, *, calibrated: bool) -> RowSource:
    return RowSource(
        table=RowTable.SESSION,
        session_key=session_key,
        meeting_name="Bahrain Grand Prix",
        year=2024,
        key={},
        values={
            "session_name": SessionName.GRAND_PRIX,
            "date_start": date_start,
            "circuit_short_name": "Sakhir",
            "country_name": "Bahrain",
            "calibrated": calibrated,
        },
    )


def block(source: RowSource) -> ResultBlock:
    """How each row reads is tested in `test_result_text.py`; here, which rows a tool finds."""
    return ResultBlock(source, row_title(source), row_text(source))


def row_keys(result: Found | Empty | Rejected, column: str) -> list[RowKey]:
    """One key column of each row a tool found."""
    assert isinstance(result, Found)
    rows = [block.source for block in result.blocks if isinstance(block.source, RowSource)]
    assert len(rows) == len(result.blocks)
    return [row.key[column] for row in rows]


def bahrain_row(
    table: RowTable, key: Mapping[str, RowKey], values: Mapping[str, RowValue]
) -> RowSource:
    return RowSource(table, RACE_KEY, "Bahrain Grand Prix", 2024, key, values)


def result_row(result: SessionResult) -> RowSource:
    return bahrain_row(
        RowTable.SESSION_RESULT,
        {"driver_number": result.driver_number},
        {
            **DRIVERS[result.driver_number],
            "position": result.position,
            "number_of_laps": result.number_of_laps,
            "dnf": result.dnf,
            "dns": result.dns,
            "dsq": result.dsq,
            "duration": result.duration,
            "gap_to_leader_s": result.gap_to_leader_s,
            "gap_to_leader_laps": result.gap_to_leader_laps,
            "points": result.points,
        },
    )


def grid_row(grid: StartingGrid) -> RowSource:
    return RowSource(
        RowTable.STARTING_GRID,
        grid.session_key,
        "Bahrain Grand Prix",
        2024,
        {"driver_number": grid.driver_number},
        {
            **DRIVERS[grid.driver_number],
            "position": grid.position,
            "lap_duration": grid.lap_duration,
        },
    )


def by_position(grid: tuple[StartingGrid, ...]) -> list[StartingGrid]:
    return sorted(grid, key=lambda slot: slot.position)


def test_each_tool_offers_the_json_schema_of_its_input() -> None:
    facts = PostgresRaceFacts(connection_pool("postgresql://localhost/unused", 1, 1))
    tools = (FindRaces(facts, MAX_ROWS), RaceResults(facts, MAX_ROWS), DriverStrategy(facts, 1))

    assert [(tool.spec.name, tool.spec.input_schema.get("required")) for tool in tools] == [
        (ToolName.FIND_RACES, None),
        (ToolName.RACE_RESULTS, ["session_key"]),
        (ToolName.DRIVER_STRATEGY, ["session_key", "driver_number"]),
    ]


@pytest.mark.anyio
async def test_find_races_lists_the_races_of_a_year_and_whether_each_is_calibrated(
    pool: Pool, facts: PostgresRaceFacts
) -> None:
    later = a_week_later(BAHRAIN, 9480, weeks=1)
    await load(pool, later)
    calibration = Calibration(
        race_laps=57,
        compounds=(),
        drivers=(),
        residual_rmse_s=Decimal(0),
        exclusions=(),
        track_temperature=None,
        rain_readings=0,
        pit_loss=None,
        pit_stop_exclusions=(),
    )
    fingerprint = Fingerprint(content_hash(later), CALIBRATION_VERSION)
    await PostgresCalibrationStore(pool).save(9480, fingerprint, calibration, NOW)

    result = await FindRaces(facts, MAX_ROWS).run({"year": 2024})

    assert result == Found(
        (
            block(session_row(RACE_KEY, BAHRAIN.session.date_start, calibrated=False)),
            block(session_row(9480, later.session.date_start, calibrated=True)),
        ),
        omitted_rows=0,
    )


def in_season(session: CleanSession, year: int) -> CleanSession:
    return replace(session, meeting=replace(session.meeting, year=year))


@pytest.mark.anyio
async def test_the_seasons_held_are_those_with_a_race_the_earliest_first(
    pool: Pool, facts: PostgresRaceFacts
) -> None:
    await load(pool, in_season(a_week_later(BAHRAIN, 9480, weeks=1), 2025))
    await load(pool, in_season(a_week_later(BAHRAIN, 9481, weeks=2), 2025))
    await load(pool, in_season(a_week_later(BAHRAIN_QUALIFYING, 9482, weeks=3), 2023))

    assert await facts.seasons() == (2024, 2025)


@pytest.mark.parametrize("name", ["bahrain grand", "SAKHIR", "Bahrain"])
@pytest.mark.anyio
async def test_find_races_matches_a_name_in_the_meeting_circuit_or_country_ignoring_case(
    facts: PostgresRaceFacts, name: str
) -> None:
    result = await FindRaces(facts, MAX_ROWS).run({"name": name})

    assert result == Found(
        (block(session_row(RACE_KEY, BAHRAIN.session.date_start, calibrated=False)),), 0
    )


@pytest.mark.anyio
async def test_find_races_keeps_the_earliest_races_up_to_its_cap_and_counts_the_rest(
    pool: Pool, facts: PostgresRaceFacts
) -> None:
    for week in (1, 2):
        await load(pool, a_week_later(BAHRAIN, 9480 + week, weeks=week))

    result = await FindRaces(facts, max_rows=1).run({})

    assert result == Found(
        (block(session_row(RACE_KEY, BAHRAIN.session.date_start, calibrated=False)),), 2
    )


@pytest.mark.parametrize("arguments", [{"year": 2023}, {"name": "Monza"}])
@pytest.mark.anyio
async def test_find_races_says_so_when_no_race_matches(
    facts: PostgresRaceFacts, arguments: dict[str, object]
) -> None:
    assert await FindRaces(facts, MAX_ROWS).run(arguments) == Empty(
        "no race of the clean model matches"
    )


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"year": 1949}, "year: Input should be greater than or equal to 1950", id="year"
        ),
        pytest.param({"name": ""}, "name: String should have at least 1 character", id="empty"),
        pytest.param(
            {"name": "x" * 101}, "name: String should have at most 100 characters", id="long"
        ),
        pytest.param({"season": 2024}, "season: Extra inputs are not permitted", id="extra"),
    ],
)
@pytest.mark.anyio
async def test_find_races_rejects_an_invalid_input_naming_the_field(
    facts: PostgresRaceFacts, arguments: dict[str, object], message: str
) -> None:
    assert await FindRaces(facts, MAX_ROWS).run(arguments) == Rejected(message)


@pytest.mark.anyio
async def test_race_results_give_the_classification_by_position_then_the_grid(
    facts: PostgresRaceFacts,
) -> None:
    result = await RaceResults(facts, MAX_ROWS).run({"session_key": RACE_KEY})

    by_driver = {row.driver_number: row for row in BAHRAIN.results}
    assert result == Found(
        (
            *(block(result_row(by_driver[driver])) for driver in (1, 11, 55, 16)),
            *(block(grid_row(row)) for row in by_position(BAHRAIN_QUALIFYING.starting_grid)),
        ),
        omitted_rows=0,
    )


@pytest.mark.anyio
async def test_a_sprint_takes_the_grid_its_own_qualifying_set(pool: Pool) -> None:
    sprint_key, sprint_qualifying_key = RACE_KEY + 100, QUALIFYING_KEY + 100
    last = max(slot.position for slot in BAHRAIN_QUALIFYING.starting_grid)
    reversed_grid = tuple(
        replace(slot, position=last + 1 - slot.position)
        for slot in BAHRAIN_QUALIFYING.starting_grid
    )
    sprint_qualifying = as_session(
        replace(BAHRAIN_QUALIFYING, starting_grid=reversed_grid),
        sprint_qualifying_key,
        timedelta(days=-1),
    )
    sprint = as_session(BAHRAIN, sprint_key, timedelta(days=-1))
    await load(pool, BAHRAIN)
    await load(pool, BAHRAIN_QUALIFYING)
    await load(pool, named(sprint_qualifying, SessionName.SPRINT_QUALIFYING))
    await load(pool, named(sprint, SessionName.SPRINT))
    facts = PostgresRaceFacts(pool)

    race = await RaceResults(facts, MAX_ROWS).run({"session_key": RACE_KEY})
    sprint_result = await RaceResults(facts, MAX_ROWS).run({"session_key": sprint_key})

    assert grid_sources(race) == [
        grid_row(slot) for slot in by_position(BAHRAIN_QUALIFYING.starting_grid)
    ]
    assert grid_sources(sprint_result) == [
        grid_row(replace(slot, session_key=sprint_qualifying_key))
        for slot in by_position(reversed_grid)
    ]


@pytest.mark.anyio
async def test_race_results_without_the_qualifying_session_give_no_grid(pool: Pool) -> None:
    await load(pool, BAHRAIN)

    result = await RaceResults(PostgresRaceFacts(pool), MAX_ROWS).run({"session_key": RACE_KEY})

    assert isinstance(result, Found)
    assert grid_sources(result) == []
    assert len(result.blocks) == len(BAHRAIN.results)


def named(session: CleanSession, name: SessionName) -> CleanSession:
    return replace(session, session=replace(session.session, session_name=name))


def grid_sources(result: Found | Empty | Rejected) -> list[RowSource]:
    assert isinstance(result, Found)
    return [
        source
        for source in (block.source for block in result.blocks)
        if isinstance(source, RowSource) and source.table is RowTable.STARTING_GRID
    ]


@pytest.mark.anyio
async def test_race_results_put_unclassified_drivers_last_by_number(pool: Pool) -> None:
    results = tuple(
        replace(row, position=None, dnf=True) if row.driver_number in {1, 11} else row
        for row in BAHRAIN.results
    )
    await load(pool, replace(BAHRAIN, results=results))

    result = await RaceResults(PostgresRaceFacts(pool), MAX_ROWS).run({"session_key": RACE_KEY})

    assert row_keys(result, "driver_number") == [55, 16, 1, 11]


@pytest.mark.anyio
async def test_race_results_are_cut_at_the_cap(facts: PostgresRaceFacts) -> None:
    result = await RaceResults(facts, max_rows=3).run({"session_key": RACE_KEY})

    assert isinstance(result, Found)
    assert (len(result.blocks), result.omitted_rows) == (3, 5)


@pytest.mark.anyio
async def test_race_results_of_a_session_without_them_say_so(pool: Pool) -> None:
    await load(pool, replace(BAHRAIN, results=()))

    result = await RaceResults(PostgresRaceFacts(pool), MAX_ROWS).run({"session_key": RACE_KEY})

    assert result == Empty("session_key 9472 has no classification or starting grid")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"session_key": 9999}, "session_key 9999 is not in the clean model", id="unknown"
        ),
        pytest.param({"session_key": 0}, "session_key: Input should be greater than 0", id="zero"),
        pytest.param({}, "session_key: Field required", id="missing"),
    ],
)
@pytest.mark.anyio
async def test_race_results_reject_a_session_the_clean_model_lacks(
    facts: PostgresRaceFacts, arguments: dict[str, object], message: str
) -> None:
    assert await RaceResults(facts, MAX_ROWS).run(arguments) == Rejected(message)


PIT_LANE_START, RACE_PACE_LAP = 1, 25
STOP_LAPS = (17, 18, 37, 38)
OUT_LAPS = (PIT_LANE_START, 18, 38)


def with_stops(session: CleanSession, pits: tuple[Pit, ...]) -> CleanSession:
    """The session with `pits` as its pit rows, and driver 1 starting from the pit lane, ending
    laps 17 and 37 in it (the sample's pit rows of driver 1) and running `RACE_PACE_LAP`."""
    others = tuple(lap for lap in session.laps if lap.driver_number != 1)
    template = next(lap for lap in session.laps if lap.driver_number == 1)
    numbers = sorted(
        {lap.lap_number for lap in session.laps if lap.driver_number == 1}
        | {RACE_PACE_LAP, *STOP_LAPS}
    )
    laps = tuple(
        replace(template, lap_number=number, is_pit_out_lap=number in OUT_LAPS)
        for number in numbers
    )
    return replace(session, laps=(*others, *laps), pits=pits)


def driver_1_pits(session: CleanSession) -> tuple[Pit, ...]:
    return tuple(pit for pit in session.pits if pit.driver_number == 1)


def strategy_of_driver_1(laps: tuple[Lap, ...], pits: tuple[Pit, ...]) -> Found:
    """Driver 1's stints, the laps of each stop, then the pit rows of those stops."""
    stints = [
        (1, Compound.SOFT, 1, 17, 3),
        (2, Compound.HARD, 18, 37, 0),
        (3, Compound.SOFT, 38, 57, 0),
    ]
    return Found(
        (
            *(
                block(
                    bahrain_row(
                        RowTable.STINT,
                        {"driver_number": 1, "stint_number": number},
                        {
                            **DRIVERS[1],
                            "compound": compound,
                            "lap_start": lap_start,
                            "lap_end": lap_end,
                            "tyre_age_at_start": tyre_age,
                        },
                    )
                )
                for number, compound, lap_start, lap_end, tyre_age in stints
            ),
            *(
                block(lap_row(lap))
                for lap in laps
                if lap.driver_number == 1 and lap.lap_number in STOP_LAPS
            ),
            *(
                block(
                    bahrain_row(
                        RowTable.PIT,
                        {"driver_number": 1, "lap_number": pit.lap_number},
                        {
                            **DRIVERS[1],
                            "date": pit.date,
                            "lane_duration": pit.lane_duration,
                            "stop_duration": pit.stop_duration,
                        },
                    )
                )
                for pit in pits
            ),
        ),
        omitted_rows=0,
    )


@pytest.mark.anyio
async def test_driver_strategy_gives_the_stints_the_laps_of_each_stop_then_its_pit_row(
    pool: Pool,
) -> None:
    session = with_stops(BAHRAIN, BAHRAIN.pits)
    await load(pool, session)

    result = await DriverStrategy(PostgresRaceFacts(pool), MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 1}
    )

    assert result == strategy_of_driver_1(session.laps, driver_1_pits(BAHRAIN))


@pytest.mark.anyio
async def test_driver_strategy_reads_the_stops_of_a_race_without_pit_rows(pool: Pool) -> None:
    session = with_stops(BAHRAIN, pits=())
    await load(pool, session)

    result = await DriverStrategy(PostgresRaceFacts(pool), MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 1}
    )

    assert result == strategy_of_driver_1(session.laps, pits=())


@pytest.mark.anyio
async def test_driver_strategy_leaves_out_a_pit_row_no_out_lap_follows(pool: Pool) -> None:
    stops = driver_1_pits(BAHRAIN)
    no_out_lap = replace(
        stops[0], lap_number=RACE_PACE_LAP, date=stops[0].date + timedelta(minutes=12)
    )
    session = with_stops(BAHRAIN, (*BAHRAIN.pits, no_out_lap))
    await load(pool, session)

    result = await DriverStrategy(PostgresRaceFacts(pool), MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 1}
    )

    assert result == strategy_of_driver_1(session.laps, stops)


@pytest.mark.anyio
async def test_driver_strategy_of_a_driver_without_stints_or_stops_says_so(pool: Pool) -> None:
    await load(
        pool,
        replace(
            BAHRAIN,
            stints=tuple(row for row in BAHRAIN.stints if row.driver_number != 16),
            pits=tuple(row for row in BAHRAIN.pits if row.driver_number != 16),
        ),
    )

    result = await DriverStrategy(PostgresRaceFacts(pool), MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 16}
    )

    assert result == Empty("driver_number 16 has no stints or pit stops in session_key 9472")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"session_key": RACE_KEY, "driver_number": 44},
            "driver_number 44 did not take part in session_key 9472",
            id="driver",
        ),
        pytest.param(
            {"session_key": 9999, "driver_number": 1},
            "session_key 9999 is not in the clean model",
            id="session",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "driver_number": "one"},
            "driver_number: Input should be a valid integer, unable to parse string as an integer",
            id="type",
        ),
    ],
)
@pytest.mark.anyio
async def test_driver_strategy_rejects_ids_the_clean_model_lacks(
    facts: PostgresRaceFacts, arguments: dict[str, object], message: str
) -> None:
    assert await DriverStrategy(facts, MAX_ROWS).run(arguments) == Rejected(message)


@pytest.mark.anyio
async def test_a_tool_whose_store_is_unreachable_fails(postgres_uri: str) -> None:
    pool: Pool = connection_pool(postgres_uri, max_size=1, connect_timeout_s=CONNECT_TIMEOUT_S)

    with pytest.raises(ToolFailedError, match="PoolClosed"):
        await RaceResults(PostgresRaceFacts(pool), MAX_ROWS).run({"session_key": RACE_KEY})


@pytest.mark.usefixtures("facts")
@pytest.mark.anyio
async def test_a_write_inside_the_read_only_transaction_is_refused(pool: Pool) -> None:
    async with read_only(pool) as connection:
        with pytest.raises(errors.ReadOnlySqlTransaction):
            await connection.execute("DELETE FROM session WHERE session_key = %s", [RACE_KEY])


@pytest.mark.anyio
async def test_declining_names_its_reason_and_one_of_our_suggestions() -> None:
    result = await DeclineQuestion().run(
        {"reason": "future_race", "suggestion_id": SuggestionId.NORRIS_MONZA_STOPS}
    )

    assert result == Declined(DeclineReason.FUTURE_RACE, SuggestionId.NORRIS_MONZA_STOPS)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"reason": "future_race", "suggestion_id": "who_wins_next"},
            "suggestion_id: Input should be 'norris_monza_stops', 'silverstone_winner',"
            " 'leclerc_monza_two_stops' or 'two_compounds_rule'",
            id="suggestion",
        ),
        pytest.param(
            {"reason": "boring", "suggestion_id": "silverstone_winner"},
            "reason: Input should be 'future_race', 'live_data', 'season_not_loaded',"
            " 'not_formula_1' or 'other'",
            id="reason",
        ),
    ],
)
@pytest.mark.anyio
async def test_a_decline_outside_our_reasons_or_suggestions_is_rejected(
    arguments: dict[str, object], message: str
) -> None:
    assert await DeclineQuestion().run(arguments) == Rejected(message)


def test_the_decline_offers_the_json_schema_of_its_input() -> None:
    spec = DeclineQuestion().spec

    assert (spec.name, spec.input_schema.get("required")) == (
        ToolName.DECLINE_QUESTION,
        ["reason", "suggestion_id"],
    )


def lap_row(lap: Lap) -> RowSource:
    return bahrain_row(
        RowTable.LAP,
        {"driver_number": lap.driver_number, "lap_number": lap.lap_number},
        {
            **DRIVERS[lap.driver_number],
            "date_start": lap.date_start,
            "lap_duration": lap.lap_duration,
            "duration_sector_1": lap.duration_sector_1,
            "duration_sector_2": lap.duration_sector_2,
            "duration_sector_3": lap.duration_sector_3,
            "i1_speed": lap.i1_speed,
            "i2_speed": lap.i2_speed,
            "st_speed": lap.st_speed,
            "is_pit_out_lap": lap.is_pit_out_lap,
        },
    )


def message_row(message: RaceControl) -> RowSource:
    return bahrain_row(
        RowTable.RACE_CONTROL,
        {"seq": message.seq},
        {
            "date": message.date,
            "category": message.category,
            "flag": message.flag,
            "scope": message.scope,
            "sector": message.sector,
            "driver_number": message.driver_number,
            "lap_number": message.lap_number,
            "qualifying_phase": message.qualifying_phase,
            "message": message.message,
        },
    )


def weather_row(reading: Weather) -> RowSource:
    return bahrain_row(
        RowTable.WEATHER,
        {"date": reading.date},
        {
            "air_temperature": reading.air_temperature,
            "track_temperature": reading.track_temperature,
            "humidity": reading.humidity,
            "pressure": reading.pressure,
            "rainfall": reading.rainfall,
            "wind_speed": reading.wind_speed,
            "wind_direction": reading.wind_direction,
        },
    )


def readings_every_minute(count: int) -> tuple[Weather, ...]:
    first = BAHRAIN.weather[0]
    return tuple(
        replace(first, date=first.date + timedelta(minutes=minute)) for minute in range(count)
    )


async def calibrated(pool: Pool) -> PostgresRaceFacts:
    """Bahrain carrying the ten-lap calibration of `tests.simulated_race`, its driver 1 only."""
    session = BAHRAIN
    await load(pool, session)
    calibration = replace(CALIBRATION, drivers=CALIBRATION.drivers[:1])
    fingerprint = Fingerprint(content_hash(session), CALIBRATION_VERSION)
    await PostgresCalibrationStore(pool).save(RACE_KEY, fingerprint, calibration, NOW)
    return PostgresRaceFacts(pool)


def simulate_tool(pool: Pool, facts: PostgresRaceFacts) -> SimulateStrategiesTool:
    return SimulateStrategiesTool(facts, SimulateStrategies(PostgresCalibratedRaces(pool)))


def strategy_body(stints: tuple[StrategyStint, ...]) -> list[dict[str, object]]:
    return [
        {
            "compound": stint.compound,
            "laps": stint.laps,
            "tyre_age_at_start_laps": stint.tyre_age_at_start_laps,
        }
        for stint in stints
    ]


def test_the_t6_tools_offer_the_json_schema_of_their_input() -> None:
    pool: Pool = connection_pool("postgresql://localhost/unused", 1, 1)
    facts = PostgresRaceFacts(pool)
    tools = (
        LapTimes(facts, MAX_ROWS),
        RaceControlMessages(facts, MAX_ROWS),
        RaceWeather(facts),
        simulate_tool(pool, facts),
    )

    assert [(tool.spec.name, tool.spec.input_schema.get("required")) for tool in tools] == [
        (ToolName.LAP_TIMES, ["session_key", "driver_number", "from_lap", "to_lap"]),
        (ToolName.RACE_CONTROL, ["session_key"]),
        (ToolName.WEATHER, ["session_key"]),
        (ToolName.SIMULATE_STRATEGIES, ["session_key", "strategies"]),
    ]


@pytest.mark.anyio
async def test_lap_times_give_the_driver_laps_in_the_range_both_ends_included(
    facts: PostgresRaceFacts,
) -> None:
    result = await LapTimes(facts, MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 1, "from_lap": 2, "to_lap": 3}
    )

    laps = {lap.lap_number: lap for lap in BAHRAIN.laps if lap.driver_number == 1}
    assert result == Found((block(lap_row(laps[2])), block(lap_row(laps[3]))), omitted_rows=0)


@pytest.mark.anyio
async def test_lap_times_are_cut_at_the_cap(facts: PostgresRaceFacts) -> None:
    result = await LapTimes(facts, max_rows=3).run(
        {"session_key": RACE_KEY, "driver_number": 1, "from_lap": 1, "to_lap": 57}
    )

    assert row_keys(result, "lap_number") == [1, 2, 3]
    assert isinstance(result, Found)
    assert result.omitted_rows == 1


@pytest.mark.anyio
async def test_lap_times_outside_the_laps_held_say_so(facts: PostgresRaceFacts) -> None:
    result = await LapTimes(facts, MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 1, "from_lap": 40, "to_lap": 57}
    )

    assert result == Empty("driver_number 1 has no laps 40 to 57 in session_key 9472")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"session_key": RACE_KEY, "driver_number": 44, "from_lap": 1, "to_lap": 2},
            "driver_number 44 did not take part in session_key 9472",
            id="driver",
        ),
        pytest.param(
            {"session_key": 9999, "driver_number": 1, "from_lap": 1, "to_lap": 2},
            "session_key 9999 is not in the clean model",
            id="session",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "driver_number": 1, "from_lap": 5, "to_lap": 4},
            ": Value error, to_lap must not come before from_lap",
            id="order",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "driver_number": 1, "from_lap": 0, "to_lap": 4},
            "from_lap: Input should be greater than 0",
            id="zero",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "driver_number": 1, "from_lap": 1},
            "to_lap: Field required",
            id="missing",
        ),
    ],
)
@pytest.mark.anyio
async def test_lap_times_reject_what_the_clean_model_lacks_or_an_inverted_range(
    facts: PostgresRaceFacts, arguments: dict[str, object], message: str
) -> None:
    assert await LapTimes(facts, MAX_ROWS).run(arguments) == Rejected(message)


@pytest.mark.anyio
async def test_lap_times_of_a_driver_on_the_same_laps_from_one_lap_is_that_lap(
    facts: PostgresRaceFacts,
) -> None:
    result = await LapTimes(facts, MAX_ROWS).run(
        {"session_key": RACE_KEY, "driver_number": 16, "from_lap": 4, "to_lap": 4}
    )

    lap = next(lap for lap in BAHRAIN.laps if (lap.driver_number, lap.lap_number) == (16, 4))
    assert result == Found((block(lap_row(lap)),), omitted_rows=0)


@pytest.mark.anyio
async def test_race_control_gives_every_message_in_the_order_it_was_sent(
    facts: PostgresRaceFacts,
) -> None:
    result = await RaceControlMessages(facts, MAX_ROWS).run({"session_key": RACE_KEY})

    assert result == Found(tuple(block(message_row(row)) for row in BAHRAIN.race_control), 0)


@pytest.mark.parametrize(
    ("arguments", "seqs"),
    [
        pytest.param({"category": "Drs"}, [4, 11], id="category"),
        pytest.param({"from_lap": 2}, [11], id="from"),
        pytest.param({"to_lap": 1}, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], id="to"),
        pytest.param(
            {"from_lap": 1, "to_lap": 1, "category": "Flag"}, [1, 5, 7, 8, 9, 10], id="all"
        ),
    ],
)
@pytest.mark.anyio
async def test_race_control_filters_by_category_and_laps_leaving_out_a_message_without_a_lap(
    pool: Pool, arguments: dict[str, object], seqs: list[int]
) -> None:
    without_lap = tuple(
        replace(row, lap_number=None) if row.seq == 0 else row for row in BAHRAIN.race_control
    )
    await load(pool, replace(BAHRAIN, race_control=without_lap))

    result = await RaceControlMessages(PostgresRaceFacts(pool), MAX_ROWS).run(
        {"session_key": RACE_KEY, **arguments}
    )

    assert row_keys(result, "seq") == seqs


@pytest.mark.anyio
async def test_race_control_is_cut_at_the_cap(facts: PostgresRaceFacts) -> None:
    result = await RaceControlMessages(facts, max_rows=5).run({"session_key": RACE_KEY})

    assert isinstance(result, Found)
    assert (len(result.blocks), result.omitted_rows) == (5, 7)


@pytest.mark.anyio
async def test_race_control_without_a_matching_message_says_so(facts: PostgresRaceFacts) -> None:
    result = await RaceControlMessages(facts, MAX_ROWS).run(
        {"session_key": RACE_KEY, "category": "SafetyCar"}
    )

    assert result == Empty("no race control message of session_key 9472 matches")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"session_key": 9999}, "session_key 9999 is not in the clean model", id="session"
        ),
        pytest.param(
            {"session_key": RACE_KEY, "from_lap": 3, "to_lap": 2},
            ": Value error, to_lap must not come before from_lap",
            id="order",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "category": "Penalty"},
            "category: Input should be 'Flag', 'Other', 'SessionStatus', 'Drs', 'SafetyCar' or"
            " 'CarEvent'",
            id="category",
        ),
    ],
)
@pytest.mark.anyio
async def test_race_control_rejects_a_session_it_lacks_an_inverted_range_or_an_unknown_category(
    facts: PostgresRaceFacts, arguments: dict[str, object], message: str
) -> None:
    assert await RaceControlMessages(facts, MAX_ROWS).run(arguments) == Rejected(message)


@pytest.mark.anyio
async def test_weather_gives_one_reading_every_ten_minutes(pool: Pool) -> None:
    readings = readings_every_minute(25)
    await load(pool, replace(BAHRAIN, weather=readings))

    result = await RaceWeather(PostgresRaceFacts(pool)).run({"session_key": RACE_KEY})

    expected = (readings[0], readings[10], readings[20])
    assert result == Found(tuple(block(weather_row(reading)) for reading in expected), 0)


@pytest.mark.anyio
async def test_weather_keeps_thirty_readings_and_counts_the_rest(pool: Pool) -> None:
    await load(pool, replace(BAHRAIN, weather=readings_every_minute(321)))

    result = await RaceWeather(PostgresRaceFacts(pool)).run({"session_key": RACE_KEY})

    assert isinstance(result, Found)
    assert (len(result.blocks), result.omitted_rows) == (30, 3)


@pytest.mark.anyio
async def test_weather_of_a_session_without_readings_says_so(pool: Pool) -> None:
    await load(pool, replace(BAHRAIN, weather=()))

    result = await RaceWeather(PostgresRaceFacts(pool)).run({"session_key": RACE_KEY})

    assert result == Empty("session_key 9472 has no weather readings")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"session_key": 9999}, "session_key 9999 is not in the clean model", id="session"
        ),
        pytest.param(
            {"session_key": RACE_KEY, "from_lap": 1},
            "from_lap: Extra inputs are not permitted",
            id="extra",
        ),
    ],
)
@pytest.mark.anyio
async def test_weather_rejects_a_session_it_lacks_or_an_input_it_does_not_take(
    facts: PostgresRaceFacts, arguments: dict[str, object], message: str
) -> None:
    assert await RaceWeather(facts).run(arguments) == Rejected(message)


@pytest.mark.anyio
async def test_simulating_returns_the_simulator_answer_as_one_simulation_source(pool: Pool) -> None:
    facts = await calibrated(pool)

    result = await simulate_tool(pool, facts).run(
        {
            "session_key": RACE_KEY,
            "driver_number": 1,
            "strategies": [strategy_body(SOFT_THEN_HARD), strategy_body(HARD_ONLY)],
        }
    )

    calibration = replace(CALIBRATION, drivers=CALIBRATION.drivers[:1])
    strategies = (SOFT_THEN_HARD, HARD_ONLY)
    source = SimulationSource(
        session_key=RACE_KEY,
        meeting_name="Bahrain Grand Prix",
        year=2024,
        driver_number=1,
        strategies=strategies,
        results=simulate(calibration, strategies, 1),
        not_modelled=not_modelled(calibration),
    )
    assert result == Found(
        (ResultBlock(source, "Bahrain Grand Prix 2024, simulation", SIMULATION_TEXT),), 0
    )


SIMULATION_TEXT = "\n".join(
    (
        "simulated for car 1",
        "strategy 1: SOFT for 4 laps from tyre age 0, HARD for 6 laps from tyre age 0;"
        " stops on lap 4, losing 20.000 s; total 928.100 s; 15.100 s behind the fastest"
        " strategy; caveats: extrapolated tyre age",
        "strategy 2: HARD for 10 laps from tyre age 0; no stops; total 913.000 s; 0.000 s"
        " behind the fastest strategy; caveats: extrapolated tyre age, one dry compound",
        "not modelled: standing start, starting fuel, wind, driver aggressiveness,"
        " track temperature",
    )
)


@pytest.mark.anyio
async def test_a_strategy_the_race_cannot_run_comes_back_as_the_simulator_rejects_it(
    pool: Pool,
) -> None:
    facts = await calibrated(pool)
    too_short = (StrategyStint(Compound.HARD, 9, 0),)

    result = await simulate_tool(pool, facts).run(
        {"session_key": RACE_KEY, "strategies": [strategy_body(too_short)]}
    )

    assert isinstance(result, Found)
    (only,) = result.blocks
    assert isinstance(only.source, SimulationSource)
    assert only.source.results == (StrategyRejected(StrategyRejection.LAPS_DO_NOT_ADD_UP, None),)
    assert only.text.splitlines()[:2] == [
        "simulated for the average car",
        "strategy 1: HARD for 9 laps from tyre age 0; rejected: laps do not add up",
    ]


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(
            {"session_key": 9999, "strategies": [strategy_body(HARD_ONLY)]},
            "session_key 9999 is not in the clean model",
            id="session",
        ),
        pytest.param(
            {
                "session_key": RACE_KEY,
                "driver_number": 16,
                "strategies": [strategy_body(HARD_ONLY)],
            },
            "driver_number 16 has no calibrated pace in session_key 9472; leave it out to simulate"
            " the average car",
            id="driver",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "strategies": []},
            "strategies: List should have at least 1 item after validation, not 0",
            id="empty",
        ),
        pytest.param(
            {"session_key": RACE_KEY, "strategies": [strategy_body(HARD_ONLY)], "seed": 1},
            "seed: Extra inputs are not permitted",
            id="extra",
        ),
    ],
)
@pytest.mark.anyio
async def test_simulating_rejects_what_the_simulator_cannot_take(
    pool: Pool, arguments: dict[str, object], message: str
) -> None:
    facts = await calibrated(pool)

    assert await simulate_tool(pool, facts).run(arguments) == Rejected(message)


@pytest.mark.anyio
async def test_simulating_a_race_without_a_calibration_points_to_find_races(
    facts: PostgresRaceFacts, pool: Pool
) -> None:
    result = await simulate_tool(pool, facts).run(
        {"session_key": RACE_KEY, "strategies": [strategy_body(HARD_ONLY)]}
    )

    assert result == Rejected(
        "session_key 9472 cannot be simulated; find_races says which races can"
    )
