from dataclasses import fields
from datetime import UTC, datetime
from decimal import Decimal

from f1_strategy.adapters.assistant_tools import DRIVER_COLUMNS
from f1_strategy.adapters.result_text import COLUMNS, TABLES, row_text, row_title
from f1_strategy.domain.assistant import RowSource, RowTable
from f1_strategy.domain.clean import (
    Lap,
    Pit,
    RaceControl,
    SessionResult,
    StartingGrid,
    Stint,
    Weather,
)

ROW_CLASSES = (SessionResult, StartingGrid, Stint, Pit, Lap, RaceControl, Weather)
RACE_COLUMNS = {"session_name", "date_start", "circuit_short_name", "country_name", "calibrated"}
LAP = RowSource(
    table=RowTable.LAP,
    session_key=9590,
    meeting_name="Italian Grand Prix",
    year=2024,
    key={"driver_number": 16, "lap_number": 33},
    values={
        "lap_duration": Decimal("83.226"),
        "duration_sector_1": Decimal("27.189"),
        "i1_speed": None,
        "is_pit_out_lap": False,
        "date_start": datetime(2024, 9, 1, 13, 50, tzinfo=UTC),
    },
)


def test_every_column_a_tool_returns_has_a_label_in_words() -> None:
    returned = {f.name for cls in ROW_CLASSES for f in fields(cls)} - {"session_key"}

    assert set(COLUMNS) == returned | set(DRIVER_COLUMNS) | RACE_COLUMNS
    assert [column.label for column in COLUMNS.values() if "_" in column.label] == []


def test_every_table_has_a_name_in_words() -> None:
    assert set(TABLES) == set(RowTable)


def test_a_row_reads_as_labelled_values_with_their_units() -> None:
    assert row_title(LAP) == "Italian Grand Prix 2024, lap: car 16, lap 33"
    assert row_text(LAP) == (
        "lap time 83.226 s; sector 1 27.189 s; speed at intermediate 1 not recorded;"
        " left the pit lane no; start time 2024-09-01T13:50:00+00:00"
    )


def test_a_row_without_a_key_is_named_by_its_race_and_table() -> None:
    race = RowSource(
        table=RowTable.SESSION,
        session_key=9590,
        meeting_name="Italian Grand Prix",
        year=2024,
        key={},
        values={"circuit_short_name": "Monza", "calibrated": True},
    )

    assert row_title(race) == "Italian Grand Prix 2024, race"
    assert row_text(race) == "circuit Monza; the simulator can run it yes"
