"""The time a pit stop costs in one race, measured on its own stops (ADR 0015).

Every function here is pure. A stop is read from the laps: lap n + 1 is flagged as a pit out-lap,
so lap n is its in-lap. It costs

    (lap n + lap n + 1) - (lap n - 1 + lap n + 2)

of the same driver, and the race's pit loss is the median over its usable stops.
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from statistics import median

from f1_strategy.domain.clean import Lap
from f1_strategy.domain.clean_laps import (
    RaceRows,
    Window,
    neutralisation_windows,
    overlaps_any,
    pit_in_laps,
)

PIT_LOSS_STEP = Decimal("0.001")
# Below it a race still has its pit loss, marked as not reliable (ADR 0015).
MIN_RELIABLE_PIT_STOPS = 5


class PitStopExclusionReason(StrEnum):
    REFERENCE_IS_FIRST_LAP = "reference_is_first_lap"
    MISSING_LAP = "missing_lap"
    UNTIMED_LAP = "untimed_lap"
    NEXT_TO_ANOTHER_STOP = "next_to_another_stop"
    NEUTRALISED = "neutralised"


@dataclass(frozen=True)
class PitStopExclusion:
    reason: PitStopExclusionReason
    stops: int


@dataclass(frozen=True)
class PitLoss:
    pit_loss_s: Decimal
    stops: int

    @property
    def reliable(self) -> bool:
        return self.stops >= MIN_RELIABLE_PIT_STOPS


@dataclass(frozen=True)
class PitLossMeasurement:
    """None when no stop of the race is usable."""

    pit_loss: PitLoss | None
    exclusions: tuple[PitStopExclusion, ...]


@dataclass(frozen=True)
class _Race:
    laps: dict[tuple[int, int], Lap]
    pit_laps: frozenset[tuple[int, int]]
    neutralisations: tuple[Window, ...]


def measure_pit_loss(rows: RaceRows) -> PitLossMeasurement:
    race = _Race(
        {(lap.driver_number, lap.lap_number): lap for lap in rows.laps},
        pit_in_laps(rows.laps),
        neutralisation_windows(rows.race_control),
    )
    losses: list[Decimal] = []
    excluded: Counter[PitStopExclusionReason] = Counter()
    for driver, in_lap in sorted(race.pit_laps):
        verdict = _stop_loss(driver, in_lap, race)
        if isinstance(verdict, PitStopExclusionReason):
            excluded[verdict] += 1
        else:
            losses.append(verdict)
    exclusions = tuple(
        PitStopExclusion(reason, excluded[reason])
        for reason in PitStopExclusionReason
        if excluded[reason]
    )
    if not losses:
        return PitLossMeasurement(None, exclusions)
    return PitLossMeasurement(
        PitLoss(median(losses).quantize(PIT_LOSS_STEP), len(losses)), exclusions
    )


def _stop_loss(driver: int, n: int, race: _Race) -> Decimal | PitStopExclusionReason:
    """The loss of the stop on lap n, or the first reason in `PitStopExclusionReason` order that
    excludes it."""
    if n - 1 <= 1:
        return PitStopExclusionReason.REFERENCE_IS_FIRST_LAP
    found = [race.laps.get((driver, number)) for number in (n - 1, n, n + 1, n + 2)]
    laps = [lap for lap in found if lap is not None]
    if len(laps) < len(found):
        return PitStopExclusionReason.MISSING_LAP
    durations = [lap.lap_duration for lap in laps if lap.date_start is not None]
    timed = [duration for duration in durations if duration is not None]
    if len(timed) < len(laps):
        return PitStopExclusionReason.UNTIMED_LAP
    if any((driver, lap) in race.pit_laps for lap in (n - 2, n - 1, n + 1, n + 2)):
        return PitStopExclusionReason.NEXT_TO_ANOTHER_STOP
    if any(overlaps_any(lap, race.neutralisations) for lap in laps):
        return PitStopExclusionReason.NEUTRALISED
    before, in_lap, out_lap, after = timed
    return in_lap + out_lap - before - after
