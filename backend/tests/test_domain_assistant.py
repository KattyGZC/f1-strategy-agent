import hashlib
import random
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from f1_strategy.domain.assistant import (
    ArticleSource,
    CitationEvent,
    CitationLedger,
    RowSource,
    RowTable,
    SimulationSource,
    article_source,
    excerpt,
    source_id,
    spaced_readings,
)
from f1_strategy.domain.clean import Compound, Weather
from f1_strategy.domain.rules import RuleChunk, RuleEdition, RulesDocument
from f1_strategy.domain.strategy import NotModelled, Rejected, StrategyRejection, StrategyStint

STINT = RowSource(
    table=RowTable.STINT,
    session_key=9590,
    meeting_name="Italian Grand Prix",
    year=2024,
    key={"driver_number": 4, "stint_number": 2},
    values={"compound": "HARD", "lap_start": 17, "lap_end": 53},
)
WEATHER = RowSource(
    table=RowTable.WEATHER,
    session_key=9590,
    meeting_name="Italian Grand Prix",
    year=2024,
    key={"date": datetime(2024, 9, 1, 13, 10, tzinfo=UTC)},
    values={"track_temperature_c": 44.1, "rainfall": False},
)


def test_a_row_source_id_names_its_table_race_and_key_in_order() -> None:
    assert source_id(STINT) == "row:stint:9590:4:2"


def test_a_row_keyed_by_an_instant_names_it_in_utc_iso_format() -> None:
    assert source_id(WEATHER) == "row:weather:9590:2024-09-01T13:10:00+00:00"


def test_a_session_row_is_keyed_by_its_session_alone() -> None:
    race = RowSource(
        table=RowTable.SESSION,
        session_key=9590,
        meeting_name="Italian Grand Prix",
        year=2024,
        key={},
        values={"session_name": "Race"},
    )

    assert source_id(race) == "row:session:9590"


def test_the_first_citation_of_a_source_carries_it_and_later_ones_only_its_number() -> None:
    ledger = CitationLedger()
    ledger.record(STINT)
    ledger.record(WEATHER)

    assert ledger.cite(source_id(WEATHER)) == CitationEvent(number=1, source=WEATHER)
    assert ledger.cite(source_id(STINT)) == CitationEvent(number=2, source=STINT)
    assert ledger.cite(source_id(WEATHER)) == CitationEvent(number=1, source=None)


def test_discarded_numbers_restart_at_1_and_send_the_source_again() -> None:
    ledger = CitationLedger()
    ledger.record(STINT)
    ledger.record(WEATHER)
    ledger.cite(source_id(STINT))

    ledger.discard_numbers()

    assert ledger.cite(source_id(WEATHER)) == CitationEvent(number=1, source=WEATHER)
    assert ledger.cite(source_id(STINT)) == CitationEvent(number=2, source=STINT)


def test_a_citation_of_a_source_no_tool_returned_is_dropped() -> None:
    ledger = CitationLedger()
    ledger.record(STINT)

    assert ledger.cite("row:stint:9590:16:1") is None
    assert ledger.cite(source_id(STINT)) == CitationEvent(number=1, source=STINT)


def test_a_source_returned_twice_keeps_its_first_values() -> None:
    ledger = CitationLedger()
    ledger.record(STINT)
    ledger.record(replace(STINT, values={"compound": "SOFT"}))

    assert ledger.cite(source_id(STINT)) == CitationEvent(number=1, source=STINT)


@given(st.lists(st.sampled_from(range(4)), max_size=20))
def test_citations_are_numbered_in_order_of_first_use_and_carry_their_source_once(
    order: list[int],
) -> None:
    sources = [
        replace(STINT, key={"driver_number": number, "stint_number": 1}) for number in range(4)
    ]
    ledger = CitationLedger()
    for source in sources:
        ledger.record(source)

    citations = [ledger.cite(source_id(sources[index])) for index in order]

    first_uses = list(dict.fromkeys(order))
    expected = [
        CitationEvent(
            number=first_uses.index(index) + 1,
            source=sources[index] if order.index(index) == position else None,
        )
        for position, index in enumerate(order)
    ]
    assert citations == expected


ONE_STOP = (StrategyStint(Compound.MEDIUM, 20, 0), StrategyStint(Compound.HARD, 33, 0))
SIMULATION = SimulationSource(
    session_key=9590,
    meeting_name="Italian Grand Prix",
    year=2024,
    driver_number=16,
    strategies=(ONE_STOP,),
    results=(Rejected(StrategyRejection.LAPS_DO_NOT_ADD_UP, None),),
    not_modelled=(NotModelled.WIND,),
)
READING_START = datetime(2024, 9, 1, 13, tzinfo=UTC)
TEN_MINUTES = timedelta(minutes=10)


def test_a_simulation_is_named_by_a_digest_of_its_request() -> None:
    two_strategies = replace(SIMULATION, strategies=(ONE_STOP, ONE_STOP[1:]))
    request = "9590;16;MEDIUM/20/0,HARD/33/0|HARD/33/0"

    digest = hashlib.sha256(request.encode()).hexdigest()[:12]
    assert source_id(two_strategies) == f"simulation:{digest}"


def test_a_simulation_id_ignores_the_answer_and_the_race_name() -> None:
    answered_otherwise = replace(SIMULATION, meeting_name="Monza", results=(), not_modelled=())

    assert source_id(answered_otherwise) == source_id(SIMULATION)


def test_each_part_of_a_simulation_request_changes_its_id() -> None:
    requests = [
        SIMULATION,
        replace(SIMULATION, session_key=9591),
        replace(SIMULATION, driver_number=None),
        replace(SIMULATION, driver_number=1),
        replace(SIMULATION, strategies=(ONE_STOP, ONE_STOP)),
        replace(
            SIMULATION, strategies=((replace(ONE_STOP[0], compound=Compound.SOFT), ONE_STOP[1]),)
        ),
        replace(SIMULATION, strategies=((replace(ONE_STOP[0], laps=21), ONE_STOP[1]),)),
        replace(
            SIMULATION,
            strategies=((replace(ONE_STOP[0], tyre_age_at_start_laps=3), ONE_STOP[1]),),
        ),
        replace(SIMULATION, strategies=((ONE_STOP[0],), (ONE_STOP[1],))),
    ]

    assert len({source_id(request) for request in requests}) == len(requests)


def _reading(minutes: float) -> Weather:
    return Weather(
        session_key=9590,
        date=READING_START + timedelta(minutes=minutes),
        air_temperature=Decimal("26.1"),
        track_temperature=Decimal("44.0"),
        humidity=Decimal(40),
        pressure=Decimal("1012.3"),
        rainfall=False,
        wind_speed=Decimal("1.2"),
        wind_direction=180,
    )


def test_no_readings_keep_none() -> None:
    assert spaced_readings([], TEN_MINUTES) == ()


def test_a_single_reading_is_kept() -> None:
    assert spaced_readings([_reading(0)], TEN_MINUTES) == (_reading(0),)


def test_a_reading_exactly_the_gap_after_the_last_kept_is_kept() -> None:
    readings = [_reading(minute) for minute in (0, 9.99, 10, 19, 20.5)]

    assert spaced_readings(readings, TEN_MINUTES) == (_reading(0), _reading(10), _reading(20.5))


def test_the_gap_counts_from_the_last_reading_kept_not_from_the_last_read() -> None:
    readings = [_reading(minute) for minute in (0, 6, 12, 18, 24)]

    assert spaced_readings(readings, TEN_MINUTES) == (_reading(0), _reading(12), _reading(24))


def test_readings_are_spaced_in_date_order_whatever_order_they_come_in() -> None:
    readings = [_reading(minute) for minute in (25, 0, 11, 3)]

    assert spaced_readings(readings, TEN_MINUTES) == (_reading(0), _reading(11), _reading(25))


@given(st.sets(st.integers(min_value=0, max_value=600), min_size=1, max_size=60), st.randoms())
def test_spaced_readings_keep_the_earliest_and_no_two_closer_than_the_gap(
    minutes: set[int], shuffler: random.Random
) -> None:
    readings = [_reading(minute) for minute in sorted(minutes)]
    shuffled = shuffler.sample(readings, len(readings))

    kept = spaced_readings(shuffled, TEN_MINUTES)

    assert kept == spaced_readings(readings, TEN_MINUTES)
    assert kept[0] == readings[0]
    assert all(later.date - earlier.date >= TEN_MINUTES for earlier, later in pairwise(kept))
    dropped = [reading for reading in readings if reading not in kept]
    assert all(
        any(timedelta(0) <= reading.date - earlier.date < TEN_MINUTES for earlier in kept)
        for reading in dropped
    )


EDITION = RuleEdition(
    season=2024,
    document=RulesDocument.SPORTING,
    issue=7,
    revision=1,
    issue_date=date(2024, 7, 31),
    url="https://www.fia.com/sites/default/files/issue_7.pdf",
    sha256="a" * 64,
)
RULE = RuleChunk("55.3", 2, "SAFETY CAR", 41, "The safety car may be brought into operation.")


def test_an_article_source_points_at_its_page_of_the_fia_s_pdf() -> None:
    article = article_source(EDITION, RULE, excerpt_max_chars=600)

    assert article == ArticleSource(
        edition=EDITION,
        number="55.3",
        part=2,
        title="SAFETY CAR",
        page=41,
        excerpt="The safety car may be brought into operation.",
    )
    assert article.url == "https://www.fia.com/sites/default/files/issue_7.pdf#page=41"


def test_an_article_source_id_names_its_edition_number_and_part() -> None:
    article = article_source(EDITION, RULE, excerpt_max_chars=600)

    assert source_id(article) == "article:2024:sporting:7:1:55.3:2"
    assert source_id(replace(article, part=1)) != source_id(article)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The car will stop.", "The car will stop."),
        ("The car will stop now!", "The car will stop now!"),
        ("The car will stop now and wait", "The car will stop now…"),
        ("The car will stop nowhere", "The car will stop…"),
        ("Neutralisation-of-the-race", "Neutralisation-of-the…"),
        (" Neutralisation-of-the-race", " Neutralisation-of-th…"),
    ],
    ids=[
        "shorter",
        "the limit",
        "a word ends at the cut",
        "cut back to a word",
        "one long word",
        "a leading blank is no word to cut back to",
    ],
)
def test_an_excerpt_is_cut_at_a_word_with_an_ellipsis(text: str, expected: str) -> None:
    assert excerpt(text, max_chars=22) == expected


@given(
    text=st.text(alphabet="ab \n", max_size=80), max_chars=st.integers(min_value=2, max_value=40)
)
def test_an_excerpt_never_passes_its_limit_and_starts_the_text(text: str, max_chars: int) -> None:
    cut = excerpt(text, max_chars)

    assert len(cut) <= max_chars
    assert text.startswith(cut.removesuffix("…"))
    assert (cut == text) == (len(text) <= max_chars)
