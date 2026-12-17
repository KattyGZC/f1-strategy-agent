"""The first minute of a sampled race, as the API tests load it, with one lap that starts in
that minute and has not ended."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from httpx2 import Response
from redis.asyncio import Redis

from f1_strategy.adapters.clean_store import (
    PostgresCalibrationStore,
    PostgresCleanStore,
    connection_pool,
)
from f1_strategy.application.calibration import Fingerprint
from f1_strategy.application.transform import Load, Version
from f1_strategy.domain.clean import CleanSession, Lap, clean_session, content_hash
from f1_strategy.domain.lap_time_model import CALIBRATION_VERSION, DriverPace
from f1_strategy.domain.replay import LapCompleted, timeline
from tests.postgres import CONNECT_TIMEOUT_S
from tests.samples import RACE, sample
from tests.simulated_race import CALIBRATION

SESSION = int(RACE)
WINDOW = timedelta(seconds=60)
LAP_1_S = 30.0


def first_minute(session: CleanSession) -> CleanSession:
    """The session cut to its first minute of events, so a replay at 60x lasts one second."""
    cutoff = timeline(session).events[0].at + WINDOW
    ended_laps = {
        (event.payload.lap.driver_number, event.payload.lap.lap_number)
        for event in timeline(session).events
        if isinstance(event.payload, LapCompleted) and event.at < cutoff
    }
    return replace(
        session,
        laps=tuple(
            lap for lap in session.laps if (lap.driver_number, lap.lap_number) in ended_laps
        ),
        pits=tuple(row for row in session.pits if row.date < cutoff),
        intervals=tuple(row for row in session.intervals if row.date < cutoff),
        positions=tuple(row for row in session.positions if row.date < cutoff),
        race_control=tuple(row for row in session.race_control if row.date < cutoff),
        weather=tuple(row for row in session.weather if row.date < cutoff),
        overtakes=tuple(row for row in session.overtakes if row.date < cutoff),
        team_radio=tuple(row for row in session.team_radio if row.date < cutoff),
    )


def with_lap_1_started(session: CleanSession) -> CleanSession:
    """Lap 1 of the first driver starts `LAP_1_S` into the session; it has no duration, so it
    adds no event."""
    started_at = timeline(session).events[0].at + timedelta(seconds=LAP_1_S)
    lap = Lap(
        SESSION, session.drivers[0].driver_number, 1, started_at, None,
        None, None, None, None, None, None, is_pit_out_lap=False,
    )  # fmt: skip
    return replace(session, laps=(*session.laps, lap))


SHORT_RACE = with_lap_1_started(first_minute(clean_session(sample(RACE).raw())))
EVENTS = timeline(SHORT_RACE).events
# The ten-lap model of the strategy tests, on a driver of the sample: a calibrated driver must
# have driven in the race.
CALIBRATED_DRIVER = min(driver.driver_number for driver in SHORT_RACE.drivers)
RACE_CALIBRATION = replace(
    CALIBRATION, drivers=(DriverPace(CALIBRATED_DRIVER, Decimal("0.3"), 40),)
)


async def load(postgres_uri: str, session: CleanSession) -> None:
    async with connection_pool(postgres_uri, 1, CONNECT_TIMEOUT_S) as pool:
        store = PostgresCleanStore(pool)
        version = Version("input-1", "1")
        async with store.claim(SESSION, version, EVENTS[0].at) as claim:
            assert claim is not None
            await claim.replace(Load(session, version, content_hash(session), EVENTS[0].at))


async def calibrate(postgres_uri: str) -> None:
    async with connection_pool(postgres_uri, 1, CONNECT_TIMEOUT_S) as pool:
        fingerprint = Fingerprint(content_hash(SHORT_RACE), CALIBRATION_VERSION)
        await PostgresCalibrationStore(pool).save(
            SESSION, fingerprint, RACE_CALIBRATION, EVENTS[0].at
        )


def assistant_database(redis_uri: str) -> str:
    """The same test server, another database: the assistant's keys stay apart, as in the stack."""
    return redis_uri.removesuffix("/0") + "/1"


async def flush(redis_uri: str) -> None:
    """Empties every database of the server: the replays' and the assistant's."""
    client = Redis.from_url(redis_uri)
    await client.flushall()
    await client.aclose()


def error_body(response: Response, code: str, detail: str) -> dict[str, str]:
    """The error the API answers, under the request id it returned."""
    return {"detail": detail, "code": code, "request_id": response.headers["x-request-id"]}
