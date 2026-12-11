"""The assistant's tools (ADR 0023): the data tools, the simulation, and the decline. Each
validates the model's input with its Pydantic model. A data tool reads the clean model through
the clean store and returns each row as a citable block whose source holds the row as read
(ADR 0021); a result past its cap is cut and says how many rows it left out. The simulation
runs the simulator's own use case and returns its answer as one citable block."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    ValidationError,
    model_validator,
)

from f1_strategy.adapters.assistant_suggestions import SuggestionId
from f1_strategy.adapters.clean_store import (
    LapRange,
    MessageFilter,
    PostgresRaceFacts,
    RaceHeader,
    RaceListing,
)
from f1_strategy.adapters.embeddings import VoyageError
from f1_strategy.adapters.rule_store import PostgresRuleIndex
from f1_strategy.adapters.simulation_bodies import SimulationRequest
from f1_strategy.application.assistant import (
    Declined,
    Empty,
    Found,
    Rejected,
    ResultBlock,
    ToolFailedError,
    ToolSpec,
)
from f1_strategy.application.embedding import EmbeddingModel, QueryEmbedder
from f1_strategy.application.simulation import RaceNotCalibratedError, SimulateStrategies
from f1_strategy.domain.assistant import (
    ArticleSource,
    DeclineReason,
    RowKey,
    RowSource,
    RowTable,
    RowValue,
    SimulationSource,
    ToolName,
    article_source,
    spaced_readings,
)
from f1_strategy.domain.clean import CleanRow, DriverSession, RaceControlCategory, SessionResult
from f1_strategy.domain.rules import RuleChunk, RuleEdition, edition_in_force, latest_edition
from f1_strategy.domain.strategy import (
    DriverNotCalibratedError,
    Simulated,
    StrategyResult,
    StrategyStint,
)
from f1_strategy.domain.strategy import Rejected as StrategyRejected

FIRST_SEASON = 1950
RACE_NAME_MAX_CHARS = 100
RULES_QUERY_MAX_CHARS = 200
DRIVER_COLUMNS = ("name_acronym", "full_name", "team_name")
# The weather of a race is read one reading every 10 minutes, at most 30 (ADR 0023).
WEATHER_READING_GAP = timedelta(minutes=10)
WEATHER_MAX_READINGS = 30


class FindRacesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year: int | None = Field(default=None, ge=FIRST_SEASON)
    name: str | None = Field(default=None, min_length=1, max_length=RACE_NAME_MAX_CHARS)


class RaceResultsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_key: PositiveInt


class DriverStrategyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_key: PositiveInt
    driver_number: PositiveInt


class LapTimesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_key: PositiveInt
    driver_number: PositiveInt
    from_lap: PositiveInt
    to_lap: PositiveInt

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        _check_order(self.from_lap, self.to_lap)
        return self


class RaceControlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_key: PositiveInt
    from_lap: PositiveInt | None = None
    to_lap: PositiveInt | None = None
    category: RaceControlCategory | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.from_lap is not None and self.to_lap is not None:
            _check_order(self.from_lap, self.to_lap)
        return self


class WeatherInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_key: PositiveInt


class SimulateStrategiesInput(SimulationRequest):
    model_config = ConfigDict(extra="forbid")


class DeclineQuestionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: DeclineReason
    suggestion_id: SuggestionId


class FindRaces:
    def __init__(self, facts: PostgresRaceFacts, max_rows: int) -> None:
        self._facts = facts
        self._max_rows = max_rows

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.FIND_RACES, FindRacesInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        request = _parse(FindRacesInput, arguments)
        if isinstance(request, Rejected):
            return request
        listings = await self._facts.races(request.year, request.name, self._max_rows)
        if not listings.races:
            return Empty("no race of the clean model matches")
        blocks = tuple(_block(_race_source(race)) for race in listings.races)
        return Found(blocks, listings.matches - len(blocks))


class RaceResults:
    def __init__(self, facts: PostgresRaceFacts, max_rows: int) -> None:
        self._facts = facts
        self._max_rows = max_rows

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.RACE_RESULTS, RaceResultsInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        request = _parse(RaceResultsInput, arguments)
        if isinstance(request, Rejected):
            return request
        classification = await self._facts.classification(request.session_key)
        if classification is None:
            return _not_loaded(request.session_key)
        results = _Rows(classification.race, classification.drivers)
        grid = classification.starting_grid
        grid_rows = _Rows(classification.race, grid.drivers)
        sources = (
            *(results.source(RowTable.SESSION_RESULT, result, ("driver_number",))
              for result in sorted(classification.results, key=_classified_order)),
            *(grid_rows.source(RowTable.STARTING_GRID, slot, ("driver_number",))
              for slot in sorted(grid.slots, key=lambda slot: slot.position)),
        )  # fmt: skip
        if not sources:
            return Empty(
                f"session_key {request.session_key} has no classification or starting grid"
            )
        return _capped(sources, self._max_rows)


class DriverStrategy:
    def __init__(self, facts: PostgresRaceFacts, max_rows: int) -> None:
        self._facts = facts
        self._max_rows = max_rows

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.DRIVER_STRATEGY, DriverStrategyInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        request = _parse(DriverStrategyInput, arguments)
        if isinstance(request, Rejected):
            return request
        session_key, driver_number = request.session_key, request.driver_number
        race = await self._facts.driver_race(session_key, driver_number)
        if race is None:
            return _not_loaded(session_key)
        if race.driver is None:
            return _not_a_driver(session_key, driver_number)
        rows = _Rows(race.race, (race.driver,))
        sources = (
            *(rows.source(RowTable.STINT, stint, ("driver_number", "stint_number"))
              for stint in race.stints),
            *(rows.source(RowTable.PIT, pit, ("driver_number", "lap_number")) for pit in race.pits),
        )  # fmt: skip
        if not sources:
            return Empty(
                f"driver_number {driver_number} has no stints or pit stops"
                f" in session_key {session_key}"
            )
        return _capped(sources, self._max_rows)


class LapTimes:
    def __init__(self, facts: PostgresRaceFacts, max_rows: int) -> None:
        self._facts = facts
        self._max_rows = max_rows

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.LAP_TIMES, LapTimesInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        request = _parse(LapTimesInput, arguments)
        if isinstance(request, Rejected):
            return request
        session_key, driver_number = request.session_key, request.driver_number
        laps = await self._facts.laps(
            LapRange(session_key, driver_number, request.from_lap, request.to_lap)
        )
        if laps is None:
            return _not_loaded(session_key)
        if laps.driver is None:
            return _not_a_driver(session_key, driver_number)
        if not laps.laps:
            return Empty(
                f"driver_number {driver_number} has no laps {request.from_lap} to"
                f" {request.to_lap} in session_key {session_key}"
            )
        rows = _Rows(laps.race, (laps.driver,))
        sources = tuple(
            rows.source(RowTable.LAP, lap, ("driver_number", "lap_number")) for lap in laps.laps
        )
        return _capped(sources, self._max_rows)


class RaceControlMessages:
    def __init__(self, facts: PostgresRaceFacts, max_rows: int) -> None:
        self._facts = facts
        self._max_rows = max_rows

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.RACE_CONTROL, RaceControlInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        request = _parse(RaceControlInput, arguments)
        if isinstance(request, Rejected):
            return request
        session_key = request.session_key
        messages = await self._facts.race_control(
            MessageFilter(session_key, request.from_lap, request.to_lap, request.category)
        )
        if messages is None:
            return _not_loaded(session_key)
        if not messages.messages:
            return Empty(f"no race control message of session_key {session_key} matches")
        sources = tuple(
            _session_source(messages.race, RowTable.RACE_CONTROL, message, ("seq",))
            for message in messages.messages
        )
        return _capped(sources, self._max_rows)


class RaceWeather:
    def __init__(self, facts: PostgresRaceFacts) -> None:
        self._facts = facts

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.WEATHER, WeatherInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        request = _parse(WeatherInput, arguments)
        if isinstance(request, Rejected):
            return request
        weather = await self._facts.weather(request.session_key)
        if weather is None:
            return _not_loaded(request.session_key)
        if not weather.readings:
            return Empty(f"session_key {request.session_key} has no weather readings")
        sources = tuple(
            _session_source(weather.race, RowTable.WEATHER, reading, ("date",))
            for reading in spaced_readings(weather.readings, WEATHER_READING_GAP)
        )
        return _capped(sources, WEATHER_MAX_READINGS)


class SimulateStrategiesTool:
    def __init__(self, facts: PostgresRaceFacts, simulate: SimulateStrategies) -> None:
        self._facts = facts
        self._simulate = simulate

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.SIMULATE_STRATEGIES, SimulateStrategiesInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        """A strategy the race cannot run is part of the answer, as the simulator rejects it."""
        request = _parse(SimulateStrategiesInput, arguments)
        if isinstance(request, Rejected):
            return request
        session_key, driver_number = request.session_key, request.driver_number
        race = await self._facts.race(session_key)
        if race is None:
            return _not_loaded(session_key)
        strategies = request.stints()
        try:
            simulation = await self._simulate(session_key, driver_number, strategies)
        except RaceNotCalibratedError:
            return Rejected(
                f"session_key {session_key} cannot be simulated; find_races says which races can"
            )
        except DriverNotCalibratedError:
            return Rejected(
                f"driver_number {driver_number} has no calibrated pace in session_key"
                f" {session_key}; leave it out to simulate the average car"
            )
        source = SimulationSource(
            session_key=session_key,
            meeting_name=race.meeting_name,
            year=race.year,
            driver_number=driver_number,
            strategies=strategies,
            results=simulation.results,
            not_modelled=simulation.not_modelled,
        )
        return Found((_simulation_block(source),), 0)


class SearchRulesInput(BaseModel):
    """Exactly one of `session_key` (the edition in force at that race) or `season` (its latest
    edition); the tool says so when both or neither are given."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=RULES_QUERY_MAX_CHARS)
    session_key: PositiveInt | None = None
    season: int | None = Field(default=None, ge=FIRST_SEASON)


@dataclass(frozen=True)
class RulesSearch:
    model: EmbeddingModel
    top_k: int
    min_score: float
    excerpt_max_chars: int


class EditionNotEmbeddedError(RuntimeError):
    def __init__(self, edition: RuleEdition) -> None:
        super().__init__(
            f"edition {edition.key} has no embedded chunk; run make embed YEAR={edition.season}"
        )


class SearchRules:
    def __init__(
        self,
        facts: PostgresRaceFacts,
        index: PostgresRuleIndex,
        embedder: QueryEmbedder,
        manifest: Sequence[RuleEdition],
        search: RulesSearch,
    ) -> None:
        self._facts = facts
        self._index = index
        self._embedder = embedder
        self._manifest = manifest
        self._search = search

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.SEARCH_RULES, SearchRulesInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Found | Empty | Rejected:
        """An edition in force that was never embedded is a broken install, not a tool failure."""
        request = _parse(SearchRulesInput, arguments)
        if isinstance(request, Rejected):
            return request
        edition = await self._edition(request)
        if not isinstance(edition, RuleEdition):
            return edition
        try:
            query = await self._embedder.embed_query(request.query)
        except VoyageError as error:
            raise ToolFailedError(str(error)) from error
        search = self._search
        scored = await self._index.search(edition.key, search.model, query, search.top_k)
        if not scored:
            raise EditionNotEmbeddedError(edition)
        passing = [one.chunk for one in scored if one.score >= search.min_score]
        if not passing:
            return Empty(f"no article of {_edition_name(edition)} matches the query")
        blocks = tuple(
            _article_block(article_source(edition, chunk, search.excerpt_max_chars), chunk)
            for chunk in passing
        )
        return Found(blocks, 0)

    async def _edition(self, request: SearchRulesInput) -> RuleEdition | Empty | Rejected:
        match request.session_key, request.season:
            case int() as session_key, None:
                race = await self._facts.race(session_key)
                if race is None:
                    return _not_loaded(session_key)
                in_force = edition_in_force(self._manifest, race.year, race.date_start)
                if in_force is None:
                    return Empty(
                        f"no edition of the {race.year} regulations was published before"
                        f" session_key {session_key}"
                    )
                return in_force
            case None, int() as season:
                latest = latest_edition(self._manifest, season)
                if latest is None:
                    return Empty(f"the regulations of {season} are not held")
                return latest
            case _:
                return Rejected("give exactly one of session_key or season")


class DeclineQuestion:
    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(ToolName.DECLINE_QUESTION, DeclineQuestionInput.model_json_schema())

    async def run(self, arguments: Mapping[str, object]) -> Declined | Rejected:
        request = _parse(DeclineQuestionInput, arguments)
        if isinstance(request, Rejected):
            return request
        return Declined(request.reason, request.suggestion_id)


class _Rows:
    """Row sources of one race, each with its driver's name and team and under the session that
    holds it. Every row read here has a foreign key to `driver_session`, so its driver is always
    there, given the drivers of the row's own session."""

    def __init__(self, race: RaceHeader, drivers: Sequence[DriverSession]) -> None:
        self._race = race
        self._drivers = {driver.driver_number: driver for driver in drivers}

    def source(self, table: RowTable, row: CleanRow, key_columns: tuple[str, ...]) -> RowSource:
        columns = asdict(row)
        driver = self._drivers[columns["driver_number"]]
        identity = {column: getattr(driver, column) for column in DRIVER_COLUMNS}
        skipped = {"session_key", *key_columns}
        return RowSource(
            table=table,
            session_key=columns["session_key"],
            meeting_name=self._race.meeting_name,
            year=self._race.year,
            key={column: columns[column] for column in key_columns},
            values=identity
            | {name: value for name, value in columns.items() if name not in skipped},
        )


def _session_source(
    race: RaceHeader, table: RowTable, row: CleanRow, key_columns: tuple[str, ...]
) -> RowSource:
    """A row of the whole session, which names no driver to add."""
    columns = asdict(row)
    skipped = {"session_key", *key_columns}
    return RowSource(
        table=table,
        session_key=race.session_key,
        meeting_name=race.meeting_name,
        year=race.year,
        key={column: columns[column] for column in key_columns},
        values={name: value for name, value in columns.items() if name not in skipped},
    )


def _race_source(race: RaceListing) -> RowSource:
    return RowSource(
        table=RowTable.SESSION,
        session_key=race.session_key,
        meeting_name=race.meeting_name,
        year=race.year,
        key={},
        values={
            "session_name": race.session_name,
            "date_start": race.date_start,
            "circuit_short_name": race.circuit_short_name,
            "country_name": race.country_name,
            "calibrated": race.calibrated,
        },
    )


def _classified_order(result: SessionResult) -> tuple[bool, int, int]:
    """Classified drivers by position, then the rest by number."""
    if result.position is None:
        return True, 0, result.driver_number
    return False, result.position, result.driver_number


def _article_block(source: ArticleSource, chunk: RuleChunk) -> ResultBlock:
    """The model reads the rule whole; the panel shows the source's excerpt."""
    title = f"{_edition_name(source.edition)}, article {source.number} {source.title}"
    return ResultBlock(source, title, chunk.text)


def _edition_name(edition: RuleEdition) -> str:
    revision = f" V{edition.revision}" if edition.revision > 1 else ""
    return (
        f"the {edition.season} Sporting Regulations, Issue {edition.issue}{revision}"
        f" of {edition.issue_date.isoformat()}"
    )


def _capped(sources: Sequence[RowSource], max_rows: int) -> Found:
    kept = sources[:max_rows]
    return Found(tuple(_block(source) for source in kept), len(sources) - len(kept))


def _simulation_block(source: SimulationSource) -> ResultBlock:
    """The model reads each strategy's outcome; its laps one by one are left to the panel."""
    car = (
        "the average car"
        if source.driver_number is None
        else f"driver_number {source.driver_number}"
    )
    strategies = zip(source.strategies, source.results, strict=True)
    lines = (
        f"simulated for: {car}",
        *(
            f"strategy {number}: {_strategy_text(stints, result)}"
            for number, (stints, result) in enumerate(strategies, start=1)
        ),
        f"not_modelled: {_listed(source.not_modelled)}",
    )
    return ResultBlock(source, f"{source.meeting_name} {source.year}, simulation", "\n".join(lines))


def _strategy_text(stints: Sequence[StrategyStint], result: StrategyResult) -> str:
    plan = ", ".join(
        f"{stint.compound} {stint.laps} laps from tyre age {stint.tyre_age_at_start_laps}"
        for stint in stints
    )
    if isinstance(result, StrategyRejected):
        return f"{plan}; rejected: {result.reason}; stint_number: {_shown(result.stint_number)}"
    return f"{plan}; {_simulated_text(result)}"


def _simulated_text(result: Simulated) -> str:
    stops = ", ".join(f"in_lap {stop.in_lap} pit_loss_s {stop.pit_loss_s}" for stop in result.stops)
    return (
        f"stops: {stops or 'none'}; total_s: {result.total_s};"
        f" gap_to_fastest_s: {result.gap_to_fastest_s}; caveats: {_listed(result.caveats)}"
    )


def _listed(values: Sequence[str]) -> str:
    return ", ".join(values) or "none"


def _block(source: RowSource) -> ResultBlock:
    title = f"{source.meeting_name} {source.year}, {source.table}"
    key = ", ".join(f"{column} {value}" for column, value in source.key.items())
    text = "; ".join(f"{column}: {_shown(value)}" for column, value in source.values.items())
    return ResultBlock(source, f"{title} {key}" if key else title, text)


def _shown(value: RowValue | RowKey) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _not_loaded(session_key: int) -> Rejected:
    return Rejected(f"session_key {session_key} is not in the clean model")


def _not_a_driver(session_key: int, driver_number: int) -> Rejected:
    return Rejected(f"driver_number {driver_number} did not take part in session_key {session_key}")


def _check_order(from_lap: int, to_lap: int) -> None:
    if to_lap < from_lap:
        raise ValueError("to_lap must not come before from_lap")


def _parse[M: BaseModel](model: type[M], arguments: Mapping[str, object]) -> M | Rejected:
    try:
        return model.model_validate(arguments)
    except ValidationError as error:
        return Rejected(
            "; ".join(
                f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
                for detail in error.errors(include_url=False)
            )
        )
