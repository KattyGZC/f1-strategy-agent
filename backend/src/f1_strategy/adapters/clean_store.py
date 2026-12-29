"""The clean model in PostgreSQL: the run table and the replace of a session (ADR 0008), the
read of a session's rows for its replay (ADR 0009), the catalog of loaded sessions, each
race's calibration with its pit loss (ADR 0014, ADR 0015), its read for the simulator
(ADR 0017), and the reads of the assistant's tools (ADR 0022)."""

from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from dataclasses import asdict, astuple, dataclass
from datetime import datetime
from enum import StrEnum
from typing import LiteralString

from psycopg import AsyncConnection, Error, OperationalError, sql
from psycopg.rows import TupleRow, class_row
from psycopg.types.enum import EnumInfo, register_enum
from psycopg_pool import AsyncConnectionPool

from f1_strategy.application.assistant import ToolFailedError
from f1_strategy.application.calibration import (
    CalibrationFailed,
    CalibrationResult,
    CalibrationStatus,
    Fingerprint,
    Race,
    RaceSnapshot,
    StoredCalibration,
)
from f1_strategy.application.readiness import DependencyUnavailableError
from f1_strategy.application.sessions import LoadedSession, SessionDriver, SessionEntry
from f1_strategy.application.simulation import CalibratedRace
from f1_strategy.application.transform import (
    ErrorKind,
    Load,
    RunState,
    RunStatus,
    TransientError,
    Version,
)
from f1_strategy.domain.clean import (
    CleanRecord,
    Compound,
    DriverSession,
    Flag,
    FlagScope,
    Interval,
    Lap,
    Overtake,
    Pit,
    Position,
    RaceControl,
    RaceControlCategory,
    SessionResult,
    StartingGrid,
    Stint,
    TeamRadio,
    Weather,
    column_names,
)
from f1_strategy.domain.clean_laps import ExclusionReason
from f1_strategy.domain.lap_time_model import (
    Calibration,
    CompoundFit,
    DriverPace,
    Exclusion,
    NotCalibrated,
    NotCalibratedReason,
    TrackTemperature,
)
from f1_strategy.domain.openf1 import GRID_SESSION, SessionName, SessionType
from f1_strategy.domain.pit_loss import PitLoss, PitStopExclusion, PitStopExclusionReason

type Pool = AsyncConnectionPool[AsyncConnection[TupleRow]]

type EnumTypes = tuple[tuple[str, type[StrEnum]], ...]

# The database enum type of each closed set the replayed tables hold (migration 0002).
RACE_CONTROL_ENUM_TYPES: EnumTypes = (
    ("race_control_category", RaceControlCategory),
    ("flag", Flag),
    ("flag_scope", FlagScope),
)
REPLAYED_ENUM_TYPES: EnumTypes = (("compound", Compound), *RACE_CONTROL_ENUM_TYPES)
CATALOG_ENUM_TYPES: EnumTypes = (("session_type", SessionType), ("session_name", SessionName))
# The database enum type of each closed set the calibration tables hold (migrations 0003, 0004).
CALIBRATION_ENUM_TYPES: EnumTypes = (
    ("compound", Compound),
    ("calibration_status", CalibrationStatus),
    ("not_calibrated_reason", NotCalibratedReason),
    ("exclusion_reason", ExclusionReason),
    ("pit_stop_exclusion_reason", PitStopExclusionReason),
)

SESSION_SELECT = """
    SELECT s.session_key, s.session_type, s.session_name, s.date_start, m.meeting_key, m.year,
        m.meeting_name, m.circuit_short_name, m.country_name
    FROM session s JOIN meeting m USING (meeting_key)
"""
SESSIONS_QUERY = SESSION_SELECT + "ORDER BY s.date_start DESC, s.session_key DESC"
SESSION_QUERY = SESSION_SELECT + "WHERE s.session_key = %s"
DRIVERS_QUERY = """
    SELECT driver_number, name_acronym, full_name, team_name, team_colour
    FROM driver_session WHERE session_key = %s ORDER BY driver_number
"""
LAST_LAP_QUERY = "SELECT max(lap_number) FROM lap WHERE session_key = %s"

RACES_QUERY = """
    SELECT s.session_key, r.loaded_output_hash
    FROM session s JOIN meeting m USING (meeting_key) JOIN transform_run r USING (session_key)
    WHERE m.year = %s AND s.session_name = %s ORDER BY s.session_key
"""
LOADED_SEASONS_QUERY = """
    SELECT DISTINCT m.year
    FROM session s JOIN meeting m USING (meeting_key) JOIN transform_run r USING (session_key)
    WHERE s.session_name = %s ORDER BY m.year
"""
RACE_HASH_QUERY = "SELECT loaded_output_hash FROM transform_run WHERE session_key = %s"
STORED_CALIBRATIONS_QUERY = """
    SELECT session_key, status, clean_output_hash, calibration_version
    FROM calibration_run WHERE session_key = ANY(%s)
"""
# A race has a `calibration` row only while its run is calibrated: every save deletes it first.
CALIBRATED_RACES_QUERY = """
    SELECT s.session_key, s.date_start, m.year, m.meeting_name, m.circuit_short_name,
        m.country_name, c.race_laps,
        EXISTS (SELECT FROM calibration_pit_loss p WHERE p.session_key = c.session_key)
            AS pit_loss_measured
    FROM calibration c JOIN session s USING (session_key) JOIN meeting m USING (meeting_key)
    ORDER BY s.date_start, s.session_key
"""
CALIBRATION_QUERY = """
    SELECT race_laps, residual_rmse_s, track_temperature_min_c, track_temperature_median_c,
        track_temperature_max_c, rain_readings
    FROM calibration WHERE session_key = %s
"""
COMPOUNDS_QUERY = """
    SELECT compound, base_s, degradation_s_per_lap, progress_s_per_lap, residual_rmse_s,
        clean_laps, min_tyre_age_laps, max_tyre_age_laps
    FROM calibration_compound WHERE session_key = %s ORDER BY compound
"""
CALIBRATED_DRIVERS_QUERY = """
    SELECT driver_number, pace_offset_s, clean_laps
    FROM calibration_driver WHERE session_key = %s ORDER BY driver_number
"""
EXCLUSIONS_QUERY = """
    SELECT reason, laps FROM calibration_exclusion WHERE session_key = %s ORDER BY reason
"""
PIT_LOSS_QUERY = "SELECT pit_loss_s, stops FROM calibration_pit_loss WHERE session_key = %s"
PIT_STOP_EXCLUSIONS_QUERY = """
    SELECT reason, stops FROM calibration_pit_stop_exclusion WHERE session_key = %s
    ORDER BY reason
"""
SAVE_RUN = """
    INSERT INTO calibration_run AS run (session_key, status, clean_output_hash,
        calibration_version, not_calibrated_reason, error_message, calibrated_at)
    VALUES (%(session_key)s, %(status)s, %(hash)s, %(version)s, %(reason)s, %(error)s, %(now)s)
    ON CONFLICT (session_key) DO UPDATE SET
        status = EXCLUDED.status,
        clean_output_hash = EXCLUDED.clean_output_hash,
        calibration_version = EXCLUDED.calibration_version,
        not_calibrated_reason = EXCLUDED.not_calibrated_reason,
        error_message = EXCLUDED.error_message,
        calibrated_at = EXCLUDED.calibrated_at
"""
SAVE_CALIBRATION = """
    INSERT INTO calibration (session_key, race_laps, residual_rmse_s, track_temperature_min_c,
        track_temperature_median_c, track_temperature_max_c, rain_readings)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
"""
SAVE_COMPOUND = """
    INSERT INTO calibration_compound (session_key, compound, base_s, degradation_s_per_lap,
        progress_s_per_lap, residual_rmse_s, clean_laps, min_tyre_age_laps, max_tyre_age_laps)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""
SAVE_DRIVER = """
    INSERT INTO calibration_driver (session_key, driver_number, pace_offset_s, clean_laps)
    VALUES (%s, %s, %s, %s)
"""
SAVE_EXCLUSION = "INSERT INTO calibration_exclusion (session_key, reason, laps) VALUES (%s, %s, %s)"
SAVE_PIT_LOSS = (
    "INSERT INTO calibration_pit_loss (session_key, pit_loss_s, stops) VALUES (%s, %s, %s)"
)
SAVE_PIT_STOP_EXCLUSION = """
    INSERT INTO calibration_pit_stop_exclusion (session_key, reason, stops) VALUES (%s, %s, %s)
"""

RACE_LISTING_QUERY = """
    SELECT s.session_key, s.session_name, s.date_start, m.year, m.meeting_name,
        m.circuit_short_name, m.country_name,
        EXISTS (SELECT 1 FROM calibration c WHERE c.session_key = s.session_key),
        count(*) OVER ()
    FROM session s JOIN meeting m USING (meeting_key)
    WHERE s.session_type = %(race)s
        AND (%(year)s::integer IS NULL OR m.year = %(year)s)
        AND (%(name)s::text IS NULL
            OR strpos(lower(m.meeting_name), lower(%(name)s)) > 0
            OR strpos(lower(m.circuit_short_name), lower(%(name)s)) > 0
            OR strpos(lower(m.country_name), lower(%(name)s)) > 0)
    ORDER BY s.date_start, s.session_key
    LIMIT %(limit)s
"""
HELD_SEASONS_QUERY = """
    SELECT DISTINCT m.year FROM session s JOIN meeting m USING (meeting_key)
    WHERE s.session_type = %(race)s
    ORDER BY m.year
"""
RACE_HEADER_QUERY = """
    SELECT s.session_key, s.session_name, m.year, m.meeting_name, s.date_start
    FROM session s JOIN meeting m USING (meeting_key) WHERE s.session_key = %s
"""
# One session of each name per meeting (migration 0007).
GRID_SESSION_QUERY = """
    SELECT grid.session_key FROM session asked JOIN session grid USING (meeting_key)
    WHERE asked.session_key = %(session_key)s AND grid.session_name = %(grid_session_name)s
"""
LAPS_WHERE = """
    session_key = %(session_key)s AND driver_number = %(driver_number)s
    AND lap_number BETWEEN %(from_lap)s AND %(to_lap)s
"""
# A message without a lap matches no lap bound, so a bounded read leaves it out.
RACE_CONTROL_WHERE = """
    session_key = %(session_key)s
    AND (%(from_lap)s::integer IS NULL OR lap_number >= %(from_lap)s)
    AND (%(to_lap)s::integer IS NULL OR lap_number <= %(to_lap)s)
    AND (%(category)s::race_control_category IS NULL OR category = %(category)s)
"""

RUN_COLUMNS = (
    "status, input_fingerprint, transform_version, error_kind, loaded_fingerprint, loaded_version"
)


@dataclass(frozen=True)
class RaceListing:
    session_key: int
    session_name: SessionName
    date_start: datetime
    year: int
    meeting_name: str
    circuit_short_name: str
    country_name: str
    calibrated: bool


@dataclass(frozen=True)
class RaceListings:
    """`matches` counts every race the filters match, the listed ones included."""

    races: tuple[RaceListing, ...]
    matches: int


@dataclass(frozen=True)
class RaceHeader:
    session_key: int
    session_name: SessionName
    year: int
    meeting_name: str
    date_start: datetime


@dataclass(frozen=True)
class StartingGridRows:
    """The grid as the qualifying session that set it holds it, with that session's drivers."""

    drivers: tuple[DriverSession, ...]
    slots: tuple[StartingGrid, ...]


@dataclass(frozen=True)
class RaceClassification:
    race: RaceHeader
    drivers: tuple[DriverSession, ...]
    results: tuple[SessionResult, ...]
    starting_grid: StartingGridRows


@dataclass(frozen=True)
class LapRange:
    session_key: int
    driver_number: int
    from_lap: int
    to_lap: int


@dataclass(frozen=True)
class DriverLaps:
    """`driver` is None when the driver did not take part in the session."""

    race: RaceHeader
    driver: DriverSession | None
    laps: tuple[Lap, ...]


@dataclass(frozen=True)
class MessageFilter:
    """A bound or category left None does not filter."""

    session_key: int
    from_lap: int | None
    to_lap: int | None
    category: RaceControlCategory | None


@dataclass(frozen=True)
class RaceMessages:
    race: RaceHeader
    messages: tuple[RaceControl, ...]


@dataclass(frozen=True)
class WeatherReadings:
    race: RaceHeader
    readings: tuple[Weather, ...]


@dataclass(frozen=True)
class DriverRace:
    """`driver` is None when the driver did not take part in the session."""

    race: RaceHeader
    driver: DriverSession | None
    stints: tuple[Stint, ...]
    laps: tuple[Lap, ...]
    pits: tuple[Pit, ...]


def connection_pool(postgres_uri: str, max_size: int, connect_timeout_s: int) -> Pool:
    """A closed pool sized for the workers; open it with `async with`."""
    return AsyncConnectionPool(
        postgres_uri,
        min_size=1,
        max_size=max_size,
        timeout=connect_timeout_s,
        kwargs={"connect_timeout": connect_timeout_s},
        open=False,
    )


class PostgresPing:
    """The readiness probe of the clean store (ADR 0016)."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def __call__(self) -> None:
        try:
            async with self._pool.connection() as connection:
                await connection.execute("SELECT 1")
        except Error as error:
            raise DependencyUnavailableError(type(error).__name__) from error


class PostgresClaim:
    def __init__(self, connection: AsyncConnection[TupleRow], state: RunState) -> None:
        self._connection = connection
        self._state = state

    @property
    def state(self) -> RunState:
        return self._state

    async def replace(self, load: Load) -> None:
        clean = load.clean
        meeting = clean.meeting
        columns = column_names(type(meeting))
        await self._connection.execute(
            sql.SQL(
                "INSERT INTO meeting ({columns}) VALUES ({values}) "
                "ON CONFLICT (meeting_key) DO UPDATE SET ({columns}) = ({excluded})"
            ).format(
                columns=_identifiers(columns),
                values=sql.SQL(", ").join(sql.Placeholder() * len(columns)),
                excluded=sql.SQL(", ").join(
                    sql.SQL("EXCLUDED.{}").format(sql.Identifier(column)) for column in columns
                ),
            ),
            astuple(meeting),
        )
        session_key = clean.session.session_key
        # Every row of the session cascades from here (migration 0002).
        await self._connection.execute("DELETE FROM session WHERE session_key = %s", [session_key])
        await self._copy("session", (clean.session,))
        for table, rows in clean.tables():
            await self._copy(table, rows)
        await self._connection.execute(
            """
            UPDATE transform_run SET
                status = 'succeeded',
                input_fingerprint = %(fingerprint)s,
                transform_version = %(version)s,
                attempts = 0,
                error_kind = NULL,
                error_message = NULL,
                loaded_fingerprint = %(fingerprint)s,
                loaded_version = %(version)s,
                loaded_output_hash = %(output_hash)s,
                loaded_at = %(loaded_at)s,
                updated_at = %(loaded_at)s
            WHERE session_key = %(session_key)s
            """,
            {
                "fingerprint": load.version.input_fingerprint,
                "version": load.version.transform_version,
                "output_hash": load.output_hash,
                "loaded_at": load.loaded_at,
                "session_key": session_key,
            },
        )

    async def _copy(self, table: str, rows: tuple[CleanRecord, ...]) -> None:
        if not rows:
            return
        columns = column_names(type(rows[0]))
        statement = sql.SQL("COPY {table} ({columns}) FROM STDIN").format(
            table=sql.Identifier(table), columns=_identifiers(columns)
        )
        async with self._connection.cursor().copy(statement) as copy:
            for row in rows:
                await copy.write_row(astuple(row))


class PostgresCleanStore:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def runs(self, session_keys: Collection[int]) -> dict[int, RunState]:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                f"SELECT session_key, {RUN_COLUMNS} FROM transform_run "  # noqa: S608 - RUN_COLUMNS is a constant
                "WHERE session_key = ANY(%s)",
                [list(session_keys)],
            )
            return {row[0]: _state(row[1:]) for row in await cursor.fetchall()}

    @asynccontextmanager
    async def claim(
        self, session_key: int, version: Version, now: datetime
    ) -> AsyncIterator[PostgresClaim | None]:
        """Hold the session's run row for the block: its lock lasts as long as the transaction,
        so a worker that dies releases it and leaves the session pending."""
        try:
            async with self._pool.connection() as connection:
                await connection.execute(
                    """
                    INSERT INTO transform_run
                        (session_key, status, input_fingerprint, transform_version, attempts,
                         updated_at)
                    VALUES (%s, 'pending', %s, %s, 0, %s)
                    ON CONFLICT (session_key) DO NOTHING
                    """,
                    [session_key, version.input_fingerprint, version.transform_version, now],
                )
                await connection.commit()
                async with connection.transaction():
                    cursor = await connection.execute(
                        f"SELECT {RUN_COLUMNS} FROM transform_run "  # noqa: S608 - RUN_COLUMNS is a constant
                        "WHERE session_key = %s FOR UPDATE SKIP LOCKED",
                        [session_key],
                    )
                    row = await cursor.fetchone()
                    yield None if row is None else PostgresClaim(connection, _state(row))
        except OperationalError as error:
            # Lost connections, serialization failures and deadlocks are OperationalErrors;
            # constraint violations are not, and fail the session for good.
            raise TransientError(f"{type(error).__name__}: {error}") from error

    async def record_waiting(self, session_key: int, version: Version, now: datetime) -> datetime:
        """Mark the session as waiting for raw data. updated_at keeps the moment it started
        waiting, which is returned, so the sweep can tell how long it has waited."""
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                INSERT INTO transform_run AS run
                    (session_key, status, input_fingerprint, transform_version, attempts,
                     updated_at)
                VALUES (%(session_key)s, 'waiting_raw', %(fingerprint)s, %(version)s, 0, %(now)s)
                ON CONFLICT (session_key) DO UPDATE SET
                    status = 'waiting_raw',
                    input_fingerprint = EXCLUDED.input_fingerprint,
                    transform_version = EXCLUDED.transform_version,
                    error_kind = NULL,
                    error_message = NULL,
                    updated_at = CASE WHEN run.status = 'waiting_raw'
                        THEN run.updated_at ELSE EXCLUDED.updated_at END
                RETURNING updated_at
                """,
                {
                    "session_key": session_key,
                    "fingerprint": version.input_fingerprint,
                    "version": version.transform_version,
                    "now": now,
                },
            )
            [(since,)] = await cursor.fetchall()
        waiting_since: datetime = since
        return waiting_since

    async def record_failure(
        self, session_key: int, version: Version, kind: ErrorKind, message: str, now: datetime
    ) -> None:
        """Mark the session as failed; its last load, if any, stays and stays readable."""
        async with self._pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO transform_run AS run
                    (session_key, status, input_fingerprint, transform_version, attempts,
                     error_kind, error_message, updated_at)
                VALUES (%(session_key)s, 'failed', %(fingerprint)s, %(version)s, 1, %(kind)s,
                        %(message)s, %(now)s)
                ON CONFLICT (session_key) DO UPDATE SET
                    status = 'failed',
                    input_fingerprint = EXCLUDED.input_fingerprint,
                    transform_version = EXCLUDED.transform_version,
                    attempts = run.attempts + 1,
                    error_kind = EXCLUDED.error_kind,
                    error_message = EXCLUDED.error_message,
                    updated_at = EXCLUDED.updated_at
                """,
                {
                    "session_key": session_key,
                    "fingerprint": version.input_fingerprint,
                    "version": version.transform_version,
                    "kind": kind,
                    "message": message,
                    "now": now,
                },
            )


@dataclass(frozen=True)
class SessionRows:
    laps: tuple[Lap, ...]
    stints: tuple[Stint, ...]
    pits: tuple[Pit, ...]
    intervals: tuple[Interval, ...]
    positions: tuple[Position, ...]
    race_control: tuple[RaceControl, ...]
    weather: tuple[Weather, ...]
    overtakes: tuple[Overtake, ...]
    team_radio: tuple[TeamRadio, ...]


class PostgresReplayRows:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def is_loaded(self, session_key: int) -> bool:
        async with self._pool.connection() as connection:
            return await _is_loaded(connection, session_key)

    async def timeline_rows(self, session_key: int) -> SessionRows | None:
        """The session's replayed rows, all from one snapshot: a load that commits while they
        are read is seen whole or not at all."""
        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if not await _is_loaded(connection, session_key):
                return None
            await _register_enums(connection, REPLAYED_ENUM_TYPES)
            read = _SessionReader(connection, session_key)
            return SessionRows(
                laps=await read(Lap, "lap", ("driver_number", "lap_number")),
                stints=await read(Stint, "stint", ("driver_number", "stint_number")),
                pits=await read(Pit, "pit", ("driver_number", "lap_number")),
                intervals=await read(Interval, "interval", ("driver_number", "date")),
                positions=await read(Position, "position", ("driver_number", "date")),
                race_control=await read(RaceControl, "race_control", ("seq",)),
                weather=await read(Weather, "weather", ("date",)),
                overtakes=await read(
                    Overtake,
                    "overtake",
                    ("date", "overtaking_driver_number", "overtaken_driver_number"),
                ),
                team_radio=await read(TeamRadio, "team_radio", ("driver_number", "date")),
            )


class PostgresSessionCatalog:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def sessions(self) -> tuple[LoadedSession, ...]:
        async with self._pool.connection() as connection:
            await _register_enums(connection, CATALOG_ENUM_TYPES)
            async with connection.cursor(row_factory=class_row(LoadedSession)) as cursor:
                await cursor.execute(SESSIONS_QUERY)
                return tuple(await cursor.fetchall())

    async def entry(self, session_key: int) -> SessionEntry | None:
        """The session and its drivers from one snapshot, as `timeline_rows` reads them."""
        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            await _register_enums(connection, CATALOG_ENUM_TYPES)
            async with connection.cursor(row_factory=class_row(LoadedSession)) as cursor:
                await cursor.execute(SESSION_QUERY, [session_key])
                session = await cursor.fetchone()
            if session is None:
                return None
            async with connection.cursor(row_factory=class_row(SessionDriver)) as cursor:
                await cursor.execute(DRIVERS_QUERY, [session_key])
                drivers = tuple(await cursor.fetchall())
            return SessionEntry(session, drivers, await _last_lap_number(connection, session_key))


@dataclass(frozen=True)
class RaceRows:
    laps: tuple[Lap, ...]
    stints: tuple[Stint, ...]
    race_control: tuple[RaceControl, ...]
    weather: tuple[Weather, ...]


class PostgresCalibrationStore:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def seasons(self) -> tuple[int, ...]:
        async with self._pool.connection() as connection:
            await _register_enums(connection, CATALOG_ENUM_TYPES)
            cursor = await connection.execute(LOADED_SEASONS_QUERY, [SessionName.GRAND_PRIX])
            return tuple(int(year) for (year,) in await cursor.fetchall())

    async def races(self, year: int) -> tuple[Race, ...]:
        async with self._pool.connection() as connection:
            await _register_enums(connection, CATALOG_ENUM_TYPES)
            cursor = await connection.execute(RACES_QUERY, [year, SessionName.GRAND_PRIX])
            return tuple(Race(int(key), str(digest)) for key, digest in await cursor.fetchall())

    async def stored(self, session_keys: Collection[int]) -> dict[int, StoredCalibration]:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(STORED_CALIBRATIONS_QUERY, [list(session_keys)])
            return {
                int(key): StoredCalibration(
                    CalibrationStatus(str(status)), Fingerprint(str(digest), str(version))
                )
                for key, status, digest, version in await cursor.fetchall()
            }

    async def snapshot(self, session_key: int) -> RaceSnapshot | None:
        """The race's rows and its transform's output hash from one snapshot, so the hash
        recorded with a calibration is the one of the rows it was fitted on."""
        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor = await connection.execute(RACE_HASH_QUERY, [session_key])
            row = await cursor.fetchone()
            if row is None or not await _is_loaded(connection, session_key):
                return None
            await _register_enums(connection, REPLAYED_ENUM_TYPES)
            read = _SessionReader(connection, session_key)
            rows = RaceRows(
                laps=await read(Lap, "lap", ("driver_number", "lap_number")),
                stints=await read(Stint, "stint", ("driver_number", "stint_number")),
                race_control=await read(RaceControl, "race_control", ("seq",)),
                weather=await read(Weather, "weather", ("date",)),
            )
            return RaceSnapshot(rows, str(row[0]))

    async def save(
        self, session_key: int, fingerprint: Fingerprint, result: CalibrationResult, now: datetime
    ) -> None:
        """The run row is written first: its lock makes a concurrent save of the same race
        wait, then replace this one whole."""
        async with self._pool.connection() as connection, connection.transaction():
            await _register_enums(connection, CALIBRATION_ENUM_TYPES)
            await connection.execute(SAVE_RUN, _run_row(session_key, fingerprint, result, now))
            for table in ("calibration", "calibration_exclusion"):
                await connection.execute(
                    sql.SQL("DELETE FROM {} WHERE session_key = %s").format(sql.Identifier(table)),
                    [session_key],
                )
            if isinstance(result, Calibration):
                await _insert_calibration(connection, session_key, result)
            if not isinstance(result, CalibrationFailed):
                await _insert_exclusions(connection, session_key, result.exclusions)


class PostgresCalibratedRaces:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def races(self) -> tuple[CalibratedRace, ...]:
        async with (
            self._pool.connection() as connection,
            connection.cursor(row_factory=class_row(CalibratedRace)) as cursor,
        ):
            await cursor.execute(CALIBRATED_RACES_QUERY)
            return tuple(await cursor.fetchall())

    async def calibration(self, session_key: int) -> Calibration | None:
        """The calibration from one snapshot, so a save that commits while it is read is seen
        whole or not at all. Each table is read in the order the calibration was built in:
        the enum order of compounds and reasons, and drivers by number."""
        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor = await connection.execute(CALIBRATION_QUERY, [session_key])
            row = await cursor.fetchone()
            if row is None:
                return None
            await _register_enums(connection, CALIBRATION_ENUM_TYPES)
            read = _CalibrationReader(connection, session_key)
            pit_loss = await read(PitLoss, PIT_LOSS_QUERY)
            race_laps, residual_rmse_s, *temperature, rain_readings = row
            return Calibration(
                race_laps=race_laps,
                compounds=await read(CompoundFit, COMPOUNDS_QUERY),
                drivers=await read(DriverPace, CALIBRATED_DRIVERS_QUERY),
                residual_rmse_s=residual_rmse_s,
                exclusions=await read(Exclusion, EXCLUSIONS_QUERY),
                track_temperature=(
                    None if temperature[0] is None else TrackTemperature(*temperature)
                ),
                rain_readings=rain_readings,
                pit_loss=pit_loss[0] if pit_loss else None,
                pit_stop_exclusions=await read(PitStopExclusion, PIT_STOP_EXCLUSIONS_QUERY),
            )


class PostgresRaceFacts:
    """What the assistant's tools read, each in one read-only snapshot (ADR 0022). A store that
    cannot be reached fails the tool; any other database error is a bug and fails the answer."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def races(self, year: int | None, name: str | None, limit: int) -> RaceListings:
        """The Race sessions of a year, or whose meeting, circuit or country contains `name`
        in any case, the earliest first."""
        parameters = {"race": SessionType.RACE, "year": year, "name": name, "limit": limit}
        async with _tool_read(self._pool) as connection:
            await _register_enums(connection, CATALOG_ENUM_TYPES)
            cursor = await connection.execute(RACE_LISTING_QUERY, parameters)
            rows = await cursor.fetchall()
        races = tuple(RaceListing(*row[:-1]) for row in rows)
        return RaceListings(races, int(rows[0][-1]) if rows else 0)

    async def seasons(self) -> tuple[int, ...]:
        """The seasons that have a Race session, the earliest first."""
        async with _tool_read(self._pool) as connection:
            await _register_enums(connection, CATALOG_ENUM_TYPES)
            cursor = await connection.execute(HELD_SEASONS_QUERY, {"race": SessionType.RACE})
            return tuple(year for (year,) in await cursor.fetchall())

    async def classification(self, session_key: int) -> RaceClassification | None:
        """None when the clean model does not hold the session."""
        async with _tool_read(self._pool) as connection:
            race = await _race_header(connection, session_key)
            if race is None:
                return None
            read = _SessionReader(connection, session_key)
            return RaceClassification(
                race,
                drivers=await read(DriverSession, "driver_session", ("driver_number",)),
                results=await read(SessionResult, "session_result", ("driver_number",)),
                starting_grid=await _starting_grid(connection, race),
            )

    async def driver_race(self, session_key: int, driver_number: int) -> DriverRace | None:
        """None when the clean model does not hold the session."""
        async with _tool_read(self._pool) as connection:
            race = await _race_header(connection, session_key)
            if race is None:
                return None
            await _register_enums(connection, (("compound", Compound),))
            read = _DriverReader(connection, session_key, driver_number)
            drivers = await read(DriverSession, "driver_session", "driver_number")
            return DriverRace(
                race,
                driver=drivers[0] if drivers else None,
                stints=await read(Stint, "stint", "stint_number"),
                laps=await read(Lap, "lap", "lap_number"),
                pits=await read(Pit, "pit", "lap_number"),
            )

    async def race(self, session_key: int) -> RaceHeader | None:
        """None when the clean model does not hold the session."""
        async with _tool_read(self._pool) as connection:
            return await _race_header(connection, session_key)

    async def laps(self, lap_range: LapRange) -> DriverLaps | None:
        """The driver's laps within the range, both ends included; None when the clean model
        does not hold the session."""
        async with _tool_read(self._pool) as connection:
            race = await _race_header(connection, lap_range.session_key)
            if race is None:
                return None
            drivers = await _DriverReader(
                connection, lap_range.session_key, lap_range.driver_number
            )(DriverSession, "driver_session", "driver_number")
            laps = await _FilteredReader(connection, LAPS_WHERE, asdict(lap_range))(
                Lap, "lap", ("lap_number",)
            )
            return DriverLaps(race, drivers[0] if drivers else None, laps)

    async def race_control(self, message_filter: MessageFilter) -> RaceMessages | None:
        """The session's messages that pass the filter, in the order race control sent them;
        None when the clean model does not hold the session."""
        async with _tool_read(self._pool) as connection:
            race = await _race_header(connection, message_filter.session_key)
            if race is None:
                return None
            await _register_enums(connection, RACE_CONTROL_ENUM_TYPES)
            messages = await _FilteredReader(
                connection, RACE_CONTROL_WHERE, asdict(message_filter)
            )(RaceControl, "race_control", ("seq",))
            return RaceMessages(race, messages)

    async def weather(self, session_key: int) -> WeatherReadings | None:
        """Every reading of the session, the earliest first; None when the clean model does
        not hold the session."""
        async with _tool_read(self._pool) as connection:
            race = await _race_header(connection, session_key)
            if race is None:
                return None
            readings = await _SessionReader(connection, session_key)(Weather, "weather", ("date",))
            return WeatherReadings(race, readings)


@asynccontextmanager
async def read_only(pool: Pool) -> AsyncIterator[AsyncConnection[TupleRow]]:
    """A connection in a read-only snapshot: PostgreSQL refuses any write made through it."""
    async with pool.connection() as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield connection


@asynccontextmanager
async def _tool_read(pool: Pool) -> AsyncIterator[AsyncConnection[TupleRow]]:
    try:
        async with read_only(pool) as connection:
            yield connection
    except OperationalError as error:
        raise ToolFailedError(type(error).__name__) from error


async def _race_header(
    connection: AsyncConnection[TupleRow], session_key: int
) -> RaceHeader | None:
    await _register_enums(connection, CATALOG_ENUM_TYPES)
    async with connection.cursor(row_factory=class_row(RaceHeader)) as cursor:
        await cursor.execute(RACE_HEADER_QUERY, [session_key])
        return await cursor.fetchone()


async def _starting_grid(
    connection: AsyncConnection[TupleRow], race: RaceHeader
) -> StartingGridRows:
    """Empty when the clean model lacks the session that set the grid."""
    parameters = {
        "session_key": race.session_key,
        "grid_session_name": GRID_SESSION[race.session_name],
    }
    cursor = await connection.execute(GRID_SESSION_QUERY, parameters)
    grid_session = await cursor.fetchone()
    if grid_session is None:
        return StartingGridRows((), ())
    read = _SessionReader(connection, int(grid_session[0]))
    return StartingGridRows(
        drivers=await read(DriverSession, "driver_session", ("driver_number",)),
        slots=await read(StartingGrid, "starting_grid", ("driver_number",)),
    )


class _DriverReader:
    def __init__(
        self, connection: AsyncConnection[TupleRow], session_key: int, driver_number: int
    ) -> None:
        self._connection = connection
        self._key = [session_key, driver_number]

    async def __call__[T: CleanRecord](
        self, row_type: type[T], table: str, order_by: str
    ) -> tuple[T, ...]:
        statement = sql.SQL(
            "SELECT {columns} FROM {table} WHERE session_key = %s AND driver_number = %s"
            " ORDER BY {key}"
        )
        query = statement.format(
            columns=_identifiers(column_names(row_type)),
            table=sql.Identifier(table),
            key=sql.Identifier(order_by),
        )
        async with self._connection.cursor(row_factory=class_row(row_type)) as cursor:
            await cursor.execute(query, self._key)
            return tuple(await cursor.fetchall())


class _FilteredReader:
    def __init__(
        self,
        connection: AsyncConnection[TupleRow],
        where: LiteralString,
        parameters: dict[str, object],
    ) -> None:
        self._connection = connection
        self._where = where
        self._parameters = parameters

    async def __call__[T: CleanRecord](
        self, row_type: type[T], table: str, order_by: tuple[str, ...]
    ) -> tuple[T, ...]:
        statement = sql.SQL("SELECT {columns} FROM {table} WHERE {where} ORDER BY {key}")
        query = statement.format(
            columns=_identifiers(column_names(row_type)),
            table=sql.Identifier(table),
            where=sql.SQL(self._where),
            key=_identifiers(order_by),
        )
        async with self._connection.cursor(row_factory=class_row(row_type)) as cursor:
            await cursor.execute(query, self._parameters)
            return tuple(await cursor.fetchall())


class _CalibrationReader:
    def __init__(self, connection: AsyncConnection[TupleRow], session_key: int) -> None:
        self._connection = connection
        self._session_key = session_key

    async def __call__[T](self, row_type: type[T], query: LiteralString) -> tuple[T, ...]:
        async with self._connection.cursor(row_factory=class_row(row_type)) as cursor:
            await cursor.execute(query, [self._session_key])
            return tuple(await cursor.fetchall())


def _run_row(
    session_key: int, fingerprint: Fingerprint, result: CalibrationResult, now: datetime
) -> dict[str, object]:
    reason = result.reason if isinstance(result, NotCalibrated) else None
    error = result.message if isinstance(result, CalibrationFailed) else None
    return {
        "session_key": session_key,
        "status": _status(result),
        "hash": fingerprint.clean_output_hash,
        "version": fingerprint.calibration_version,
        "reason": reason,
        "error": error,
        "now": now,
    }


def _status(result: CalibrationResult) -> CalibrationStatus:
    if isinstance(result, Calibration):
        return CalibrationStatus.CALIBRATED
    if isinstance(result, NotCalibrated):
        return CalibrationStatus.NOT_CALIBRATED
    return CalibrationStatus.FAILED


async def _insert_calibration(
    connection: AsyncConnection[TupleRow], session_key: int, calibration: Calibration
) -> None:
    temperature = calibration.track_temperature
    await connection.execute(
        SAVE_CALIBRATION,
        [
            session_key,
            calibration.race_laps,
            calibration.residual_rmse_s,
            *((None, None, None) if temperature is None else astuple(temperature)),
            calibration.rain_readings,
        ],
    )
    async with connection.cursor() as cursor:
        await cursor.executemany(
            SAVE_COMPOUND, [(session_key, *astuple(fit)) for fit in calibration.compounds]
        )
        await cursor.executemany(
            SAVE_DRIVER, [(session_key, *astuple(driver)) for driver in calibration.drivers]
        )
        if calibration.pit_loss is not None:
            await cursor.execute(SAVE_PIT_LOSS, (session_key, *astuple(calibration.pit_loss)))
        await cursor.executemany(
            SAVE_PIT_STOP_EXCLUSION,
            [(session_key, *astuple(exclusion)) for exclusion in calibration.pit_stop_exclusions],
        )


async def _insert_exclusions(
    connection: AsyncConnection[TupleRow], session_key: int, exclusions: tuple[Exclusion, ...]
) -> None:
    async with connection.cursor() as cursor:
        await cursor.executemany(
            SAVE_EXCLUSION, [(session_key, *astuple(exclusion)) for exclusion in exclusions]
        )


async def _last_lap_number(connection: AsyncConnection[TupleRow], session_key: int) -> int | None:
    cursor = await connection.execute(LAST_LAP_QUERY, [session_key])
    row = await cursor.fetchone()
    if row is None or row[0] is None:
        return None
    return int(row[0])


async def _is_loaded(connection: AsyncConnection[TupleRow], session_key: int) -> bool:
    cursor = await connection.execute(
        "SELECT EXISTS (SELECT 1 FROM session WHERE session_key = %s)", [session_key]
    )
    row = await cursor.fetchone()
    return row is not None and row[0] is True


class _SessionReader:
    def __init__(self, connection: AsyncConnection[TupleRow], session_key: int) -> None:
        self._connection = connection
        self._session_key = session_key

    async def __call__[T: CleanRecord](
        self, row_type: type[T], table: str, order_by: tuple[str, ...]
    ) -> tuple[T, ...]:
        statement = sql.SQL("SELECT {columns} FROM {table} WHERE session_key = %s ORDER BY {key}")
        query = statement.format(
            columns=_identifiers(column_names(row_type)),
            table=sql.Identifier(table),
            key=_identifiers(order_by),
        )
        async with self._connection.cursor(row_factory=class_row(row_type)) as cursor:
            await cursor.execute(query, [self._session_key])
            return tuple(await cursor.fetchall())


async def _register_enums(connection: AsyncConnection[TupleRow], enum_types: EnumTypes) -> None:
    for type_name, enum in enum_types:
        info = await EnumInfo.fetch(connection, type_name)
        if info is None:
            raise LookupError(f"enum type {type_name} is not in the database; run the migrations")
        register_enum(info, connection, enum, mapping={member: member.value for member in enum})


def _state(row: tuple[object, ...]) -> RunState:
    status, fingerprint, version, error_kind, loaded_fingerprint, loaded_version = row
    loaded = (
        None
        if loaded_fingerprint is None
        else Version(str(loaded_fingerprint), str(loaded_version))
    )
    return RunState(
        status=RunStatus(str(status)),
        current=Version(str(fingerprint), str(version)),
        error_kind=None if error_kind is None else ErrorKind(str(error_kind)),
        loaded=loaded,
    )


def _identifiers(columns: tuple[str, ...]) -> sql.Composed:
    return sql.SQL(", ").join(sql.Identifier(column) for column in columns)
