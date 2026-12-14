"""How a tool result reads to the model: each column as words and a unit, never its own name.

The model repeats what it reads, so a result written as `lap_duration: 83.226` came back in the
answer as "lap_duration: 83.226". Every column a tool returns has a label here, and a test holds
the set complete.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from f1_strategy.domain.assistant import RowKey, RowSource, RowTable, RowValue, SimulationSource
from f1_strategy.domain.strategy import Rejected as StrategyRejected
from f1_strategy.domain.strategy import Simulated, StrategyResult, StrategyStint


@dataclass(frozen=True)
class Column:
    label: str
    unit: str = ""


COLUMNS: Mapping[str, Column] = {
    "driver_number": Column("car"),
    "name_acronym": Column("driver code"),
    "full_name": Column("driver"),
    "team_name": Column("team"),
    "position": Column("position"),
    "number_of_laps": Column("laps completed"),
    "dnf": Column("did not finish"),
    "dns": Column("did not start"),
    "dsq": Column("disqualified"),
    "duration": Column("race time", "s"),
    "gap_to_leader_s": Column("gap to the winner", "s"),
    "gap_to_leader_laps": Column("laps behind the winner"),
    "points": Column("points"),
    "lap_duration": Column("lap time", "s"),
    "stint_number": Column("stint"),
    "compound": Column("compound"),
    "lap_start": Column("first lap"),
    "lap_end": Column("last lap"),
    "tyre_age_at_start": Column("tyre age at the start", "laps"),
    "lap_number": Column("lap"),
    "date": Column("time"),
    "lane_duration": Column("time in the pit lane", "s"),
    "stop_duration": Column("time stationary", "s"),
    "date_start": Column("start time"),
    "duration_sector_1": Column("sector 1", "s"),
    "duration_sector_2": Column("sector 2", "s"),
    "duration_sector_3": Column("sector 3", "s"),
    "i1_speed": Column("speed at intermediate 1", "km/h"),
    "i2_speed": Column("speed at intermediate 2", "km/h"),
    "st_speed": Column("speed trap", "km/h"),
    "is_pit_out_lap": Column("left the pit lane"),
    "seq": Column("message number"),
    "category": Column("category"),
    "flag": Column("flag"),
    "scope": Column("scope"),
    "sector": Column("track sector"),
    "qualifying_phase": Column("qualifying phase"),
    "message": Column("message"),
    "air_temperature": Column("air temperature", "°C"),
    "track_temperature": Column("track temperature", "°C"),
    "humidity": Column("humidity", "%"),
    "pressure": Column("air pressure", "mbar"),
    "rainfall": Column("rain"),
    "wind_speed": Column("wind speed", "m/s"),
    "wind_direction": Column("wind direction", "degrees"),
    "session_name": Column("session"),
    "circuit_short_name": Column("circuit"),
    "country_name": Column("country"),
    "calibrated": Column("the simulator can run it"),
}

TABLES: Mapping[RowTable, str] = {
    RowTable.SESSION: "race",
    RowTable.SESSION_RESULT: "classification",
    RowTable.STARTING_GRID: "starting grid",
    RowTable.STINT: "stint",
    RowTable.PIT: "pit stop",
    RowTable.LAP: "lap",
    RowTable.RACE_CONTROL: "race control message",
    RowTable.WEATHER: "weather reading",
}


def row_title(source: RowSource) -> str:
    title = f"{source.meeting_name} {source.year}, {TABLES[source.table]}"
    key = ", ".join(_phrase(column, value) for column, value in source.key.items())
    return f"{title}: {key}" if key else title


def row_text(source: RowSource) -> str:
    return "; ".join(_phrase(column, value) for column, value in source.values.items())


def simulation_text(source: SimulationSource) -> str:
    """Each strategy's outcome; its laps one by one are left to the panel."""
    car = "the average car" if source.driver_number is None else f"car {source.driver_number}"
    strategies = zip(source.strategies, source.results, strict=True)
    return "\n".join(
        (
            f"simulated for {car}",
            *(
                f"strategy {number}: {_strategy_text(stints, result)}"
                for number, (stints, result) in enumerate(strategies, start=1)
            ),
            f"not modelled: {_listed(source.not_modelled)}",
        )
    )


def _phrase(column: str, value: RowValue | RowKey) -> str:
    """Raises KeyError for a column without a label, which the label test rules out."""
    described = COLUMNS[column]
    if value is None:
        return f"{described.label} not recorded"
    if isinstance(value, bool):
        return f"{described.label} {'yes' if value else 'no'}"
    shown = value.isoformat() if isinstance(value, datetime) else str(value)
    return f"{described.label} {shown} {described.unit}".rstrip()


def _strategy_text(stints: Sequence[StrategyStint], result: StrategyResult) -> str:
    plan = ", ".join(
        f"{stint.compound} for {stint.laps} laps from tyre age {stint.tyre_age_at_start_laps}"
        for stint in stints
    )
    if isinstance(result, StrategyRejected):
        stint = "" if result.stint_number is None else f" at stint {result.stint_number}"
        return f"{plan}; rejected: {_words(result.reason)}{stint}"
    return f"{plan}; {_simulated_text(result)}"


def _simulated_text(result: Simulated) -> str:
    stops = ", ".join(f"on lap {stop.in_lap}, losing {stop.pit_loss_s} s" for stop in result.stops)
    return (
        f"{f'stops {stops}' if stops else 'no stops'}; total {result.total_s} s;"
        f" {result.gap_to_fastest_s} s behind the fastest strategy;"
        f" caveats: {_listed(result.caveats)}"
    )


def _listed(values: Sequence[StrEnum]) -> str:
    return ", ".join(_words(value) for value in values) or "none"


def _words(value: StrEnum) -> str:
    return value.value.replace("_", " ")
