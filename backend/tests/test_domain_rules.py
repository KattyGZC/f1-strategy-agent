import hashlib
import itertools
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from f1_strategy.domain.rules import (
    RULE_CHUNK_MAX_CHARS,
    RuleChunk,
    RuleEdition,
    RulesDocument,
    RulesFormatError,
    edition_in_force,
    latest_edition,
    split_edition,
)

CONTENT = b"%PDF-1.7 synthetic"
EDITION = RuleEdition(
    season=2024,
    document=RulesDocument.SPORTING,
    issue=6,
    revision=2,
    issue_date=date(2024, 4, 30),
    url="https://www.fia.com/sites/default/files/issue_6_v2.pdf",
    sha256=hashlib.sha256(CONTENT).hexdigest(),
)
SECTION_B = RuleEdition(
    season=2026,
    document=RulesDocument.SPORTING_SECTION_B,
    issue=9,
    revision=1,
    issue_date=date(2026, 10, 1),
    url="https://www.fia.com/system/files/documents/iss_09.pdf",
    sha256=hashlib.sha256(CONTENT).hexdigest(),
)
HEADER_2024 = (
    "2024 Formula 1 Sporting Regulations 2/9 30 April 2024 ",
    "(c)2024 Federation Internationale de l'Automobile  Issue 6 ",
)
HEADER_2026 = (
    "SECTION B: SPORTING REGULATIONS ",
    "0 ",
    "B ",
    "B4",
    "2026 Formula 1 Regulations - Section B [Sporting]",
    "(c)2026 Federation Internationale de l'Automobile",
    "01 October 2026",
    "Issue 09",
)
POINT_MARKERS = ("a)", "b.", "ii.")


def page_2024(*lines: str) -> str:
    return "\n".join((" ", "  ", *HEADER_2024, " ", *lines))


def page_2026(*lines: str) -> str:
    return "\n".join((HEADER_2026[0], " ", " ", *HEADER_2026[1:], *lines))


def chunk(number: str, title: str, page: int, *lines: str, part: int = 1) -> RuleChunk:
    return RuleChunk(number=number, part=part, title=title, page=page, text="\n".join(lines))


def split_2024(*lines: str) -> tuple[RuleChunk, ...]:
    return split_edition(EDITION, [page_2024("1) REGULATIONS", "1.1 First.", *lines)])[1:]


def line_of(length: int, marker: str) -> str:
    return (marker + " " + "x" * length)[:length]


def test_an_edition_is_keyed_by_season_document_issue_and_revision() -> None:
    assert EDITION.key == "2024:sporting:6:2"


def test_content_with_the_manifest_hash_does_not_differ() -> None:
    assert not EDITION.differs_from(CONTENT)


def test_content_with_another_hash_differs() -> None:
    assert EDITION.differs_from(CONTENT + b" ")


def test_a_2024_edition_has_a_chunk_per_numbered_rule_after_its_contents() -> None:
    pages = [
        page_2024(
            "0.5 Pink Text: changes.",
            "ART CONTENTS PAGE",
            "1 REGULATIONS 2",
            "APPENDIX 1: ENTRY FORM 3",
        ),
        page_2024(
            "1) REGULATIONS ",
            "1.1 The FIA will organise the Championship ",
            "which is the property of the FIA.",
            "",
            "1.2 The final text shall be the English version.",
            "2) SAFETY CAR",
            "2.1 The safety car will be driven by an FIA driver.",
        ),
    ]

    assert split_edition(EDITION, pages) == (
        chunk(
            "1.1", "REGULATIONS", 2,
            "The FIA will organise the Championship", "which is the property of the FIA.",
        ),
        chunk("1.2", "REGULATIONS", 2, "The final text shall be the English version."),
        chunk("2.1", "SAFETY CAR", 2, "The safety car will be driven by an FIA driver."),
    )  # fmt: skip


def test_a_2026_edition_titles_its_rules_by_section_and_keeps_text_before_them() -> None:
    pages = [
        page_2026("CONTENTS:", "ARTICLE B1: ORGANISATION OF A COMPETITION 4", "B1.1 General 4"),
        page_2026(
            "ARTICLE B1: ORGANISATION OF A COMPETITION",
            "Advisory Committee: SAC",
            "B1.1 General Principles",
            "B1.1.1 A Competition commences four (4) hours",
            "before FP1.",
            "B1.2 Safety Car (SC)",
            "The Safety Car will be used only if officials are in danger.",
            "B1.2.1 Deployment of SC",
            "a. The Race Director may deploy it.",
            "ARTICLE B2 : FORMAT OF A COMPETITION",
            "B2.1 Free Practice",
            "B2.1.1 Each session lasts one hour.",
        ),
    ]

    assert split_edition(SECTION_B, pages) == (
        chunk("B1", "ORGANISATION OF A COMPETITION", 2, "Advisory Committee: SAC"),
        chunk(
            "B1.1.1", "General Principles", 2, "A Competition commences four (4) hours",
            "before FP1.",
        ),
        chunk(
            "B1.2", "Safety Car (SC)", 2,
            "The Safety Car will be used only if officials are in danger.",
        ),
        chunk(
            "B1.2.1", "Safety Car (SC)", 2, "Deployment of SC",
            "a. The Race Director may deploy it.",
        ),
        chunk("B2.1.1", "Free Practice", 2, "Each session lasts one hour."),
    )  # fmt: skip


def test_a_rule_runs_across_pages_from_the_page_it_starts_on() -> None:
    pages = [
        page_2024("1) REGULATIONS", "1.1 First."),
        page_2024("1.2 The stewards may", "impose a penalty"),
        page_2024("on any driver.", "1.3 Last."),
    ]

    assert split_edition(EDITION, pages)[1:] == (
        chunk("1.2", "REGULATIONS", 2, "The stewards may", "impose a penalty", "on any driver."),
        chunk("1.3", "REGULATIONS", 3, "Last."),
    )


@pytest.mark.parametrize(
    "lines",
    [
        ("1.0 The number before the first.",),
        ("1.1 The number already read.",),
        ("1.2 The number of this rule.",),
        ("1.3, the following work may be carried out.",),
        ("1.3 which will not be considered.",),
        ("1.3d) above.",),
        ("1.3 e), f) and g).",),
        ("2.1 A rule of an article not yet opened.",),
        ("3) THE ARTICLE AFTER THE NEXT",),
        ("1) THE ARTICLE ALREADY READ",),
        ("2 THE NEXT ARTICLE IN THE CONTENTS 47",),
        ("2 minutes before the start.",),
        ("2 The next article in lowercase",),
    ],
)
def test_a_number_that_does_not_open_the_next_rule_stays_in_the_text(
    lines: tuple[str, ...],
) -> None:
    assert split_2024("1.2 The rule.", *lines) == (
        chunk("1.2", "REGULATIONS", 1, "The rule.", *lines),
    )


@pytest.mark.parametrize(
    ("line", "text"),
    [
        ("1.4 The FIA skipped a number.", "The FIA skipped a number."),
        ("1.4 a) It shall be for the stewards.", "a) It shall be for the stewards."),
        ("1.4 50 minutes before the start.", "50 minutes before the start."),
        ("1.4 \u201cSC DEPLOYED\u201d is sent.", "\u201cSC DEPLOYED\u201d is sent."),
        ("1.4 (SC) is shown.", "(SC) is shown."),
        ('1.4 "SC" boards are shown.', '"SC" boards are shown.'),
    ],
)  # fmt: skip
def test_a_number_ahead_in_its_article_opens_a_rule_when_it_reads_like_one(
    line: str, text: str
) -> None:
    assert split_2024(line) == (chunk("1.4", "REGULATIONS", 1, text),)


def test_an_article_heading_in_capitals_opens_the_article_without_its_parenthesis() -> None:
    assert split_2024("1.2 The rule.", "2 PRE-RACE PARC FERME", "2.1 The car.") == (
        chunk("1.2", "REGULATIONS", 1, "The rule."),
        chunk("2.1", "PRE-RACE PARC FERME", 1, "The car."),
    )


def test_a_number_alone_on_its_line_opens_a_rule_with_the_lines_after_it() -> None:
    assert split_2024("1.2", "The rule.") == (chunk("1.2", "REGULATIONS", 1, "The rule."),)


def test_an_article_without_text_has_no_chunk() -> None:
    assert split_2024("2) VOID", "3) THE NEXT", "3.1 The rule.") == (
        chunk("3.1", "THE NEXT", 1, "The rule."),
    )


def test_text_from_the_first_appendix_on_is_left_out() -> None:
    assert split_2024("1.2 The rule.", "APPENDIX 1", "1.3 A form.") == (
        chunk("1.2", "REGULATIONS", 1, "The rule."),
    )


def test_a_section_heading_that_does_not_move_forward_stays_in_the_text() -> None:
    pages = [
        page_2026(
            "ARTICLE B1: ORGANISATION",
            "B1.2 Officials",
            "B1.2.1 The rule.",
            "B1.1 which applies.",
            "B1.3 Meetings",
            "B1.3.1 The meeting.",
        )
    ]

    assert split_edition(SECTION_B, pages) == (
        chunk("B1.2.1", "Officials", 1, "The rule.", "B1.1 which applies."),
        chunk("B1.3.1", "Meetings", 1, "The meeting."),
    )


def test_ligatures_are_read_as_their_letters() -> None:
    assert split_2024("1.2 Classiﬁcation.") == (chunk("1.2", "REGULATIONS", 1, "Classification."),)


def test_a_rule_longer_than_the_limit_is_split_at_its_points() -> None:
    a, b, c = line_of(1400, "a)"), line_of(1400, "ii."), line_of(1400, "c)")

    assert split_2024("1.2 Points:", a, "continued", b, c) == (
        chunk("1.2", "REGULATIONS", 1, "Points:", a, "continued", b),
        chunk("1.2", "REGULATIONS", 1, c, part=2),
    )


def test_a_part_starts_on_the_page_of_its_first_line() -> None:
    a, b = line_of(2000, "a."), line_of(2000, "b.")
    pages = [page_2024("1) REGULATIONS", "1.1 Points:", a), page_2024(b)]

    assert split_edition(EDITION, pages) == (
        chunk("1.1", "REGULATIONS", 1, "Points:", a),
        chunk("1.1", "REGULATIONS", 2, b, part=2),
    )


def test_a_rule_of_exactly_the_limit_is_one_chunk() -> None:
    a = line_of(RULE_CHUNK_MAX_CHARS - len("Points:\n"), "a)")

    assert split_2024("1.2 Points:", a) == (chunk("1.2", "REGULATIONS", 1, "Points:", a),)


def test_a_point_longer_than_the_limit_is_kept_whole() -> None:
    a = line_of(RULE_CHUNK_MAX_CHARS + 1, "a)")

    assert split_2024("1.2 Points:", a) == (
        chunk("1.2", "REGULATIONS", 1, "Points:"),
        chunk("1.2", "REGULATIONS", 1, a, part=2),
    )


def test_an_empty_page_is_skipped() -> None:
    pages = [page_2024("1) REGULATIONS", "1.1 First."), " \n ", page_2024("1.2 Second.")]

    assert split_edition(EDITION, pages)[1] == chunk("1.2", "REGULATIONS", 3, "Second.")


def test_a_page_header_may_write_its_issue_in_lowercase() -> None:
    page = "\n".join(
        (
            "2023 Formula 1 Sporting Regulations 2/114 25 April 2023 ",
            "(c)2023 Federation Internationale de l'Automobile  issue 5 ",
            "1) REGULATIONS",
            "1.1 First.",
        )
    )

    assert split_edition(EDITION, [page]) == (chunk("1.1", "REGULATIONS", 1, "First."),)


def test_a_page_without_its_header_names_the_page_and_the_edition() -> None:
    pages = [page_2024("1) REGULATIONS", "1.1 First."), "1.2 Second."]

    with pytest.raises(
        RulesFormatError,
        match=r"^page 2 of edition 2024:sporting:6:2 has no page header ending in its issue$",
    ):
        split_edition(EDITION, pages)


def test_an_issue_line_past_the_length_of_a_page_header_does_not_end_one() -> None:
    page = "\n".join((*HEADER_2026[:-1], "One line more", *HEADER_2026[-1:], "B1.1.1 Rule."))

    with pytest.raises(RulesFormatError, match=r"^page 1 of edition 2026:sporting_section_b:9:1 "):
        split_edition(SECTION_B, [page])


def test_a_chunk_is_embedded_with_its_title_over_its_text() -> None:
    rule = chunk("55.3", "SAFETY CAR", 41, "55.3 The safety car will be used.")

    assert rule.embedding_input == "SAFETY CAR\n55.3 The safety car will be used."
    assert rule.content_hash == hashlib.sha256(rule.embedding_input.encode()).hexdigest()


def test_the_content_hash_follows_what_is_embedded_and_nothing_else() -> None:
    rule = chunk("55.3", "SAFETY CAR", 41, "55.3 The safety car will be used.")

    assert replace(rule, page=42, part=2, number="55.4").content_hash == rule.content_hash
    assert replace(rule, title="VIRTUAL SAFETY CAR").content_hash != rule.content_hash
    assert replace(rule, text="55.3 The safety car may be used.").content_hash != rule.content_hash


def test_an_edition_without_articles_names_the_edition() -> None:
    with pytest.raises(
        RulesFormatError,
        match=r"^edition 2026:sporting_section_b:9:1 has no article numbered as its format$",
    ):
        split_edition(SECTION_B, [page_2026("55) SAFETY CAR", "55.1 The rule.")])


words = st.lists(st.sampled_from(["the", "car", "pit", "lane", "lap", "driver"]), min_size=1)
plain_lines = words.map(" ".join)
point_lines = st.tuples(st.sampled_from(POINT_MARKERS), st.lists(plain_lines, max_size=30)).map(
    lambda point: " ".join([point[0], *point[1]])
)
rule_bodies = st.lists(st.one_of(plain_lines, point_lines), max_size=12)
articles_2024 = st.lists(st.lists(rule_bodies, min_size=1, max_size=4), min_size=1, max_size=4)
sections_2026 = st.lists(
    st.tuples(st.lists(plain_lines, max_size=2), st.lists(rule_bodies, max_size=3)),
    min_size=1,
    max_size=3,
)
articles_2026 = st.lists(sections_2026, min_size=1, max_size=3)


@dataclass
class Synthetic:
    lines: list[str] = field(default_factory=list[str])
    words: list[str] = field(default_factory=list[str])

    def text(self, *lines: str) -> None:
        self.lines.extend(lines)
        self.words.extend(word for line in lines for word in line.split())

    def rule(self, number: str, body: list[str]) -> None:
        self.lines.append(f"{number} Rule")
        self.words.append("Rule")
        self.text(*body)

    def pages(self, page: Callable[..., str], cuts: list[int]) -> list[str]:
        bounds = [0, *sorted(cuts), len(self.lines)]
        return [page(*self.lines[start:end]) for start, end in itertools.pairwise(bounds)]


def synthetic_2024(articles: list[list[list[str]]]) -> Synthetic:
    document = Synthetic()
    for article, rules in enumerate(articles, start=1):
        document.lines.append(f"{article}) ARTICLE")
        for number, body in enumerate(rules, start=1):
            document.rule(f"{article}.{number}", body)
    return document


def synthetic_2026(articles: list[list[tuple[list[str], list[list[str]]]]]) -> Synthetic:
    document = Synthetic()
    for article, sections in enumerate(articles, start=1):
        document.lines.append(f"ARTICLE B{article}: ARTICLE")
        for section, (before, rules) in enumerate(sections, start=1):
            document.lines.append(f"B{article}.{section} Section")
            document.text(*before)
            for number, body in enumerate(rules, start=1):
                document.rule(f"B{article}.{section}.{number}", body)
    return document


def page_cuts(document: Synthetic) -> st.SearchStrategy[list[int]]:
    return st.lists(st.integers(0, len(document.lines)), max_size=5)


def order(rule: RuleChunk) -> tuple[tuple[int, ...], int]:
    return tuple(int(level) for level in rule.number.removeprefix("B").split(".")), rule.part


def assert_whole_in_order_and_split_at_points(
    chunks: tuple[RuleChunk, ...], document: Synthetic
) -> None:
    assert " ".join(rule.text for rule in chunks).split() == document.words
    assert all(order(one) < order(after) for one, after in itertools.pairwise(chunks))
    for rule in chunks:
        assert len(rule.text) <= RULE_CHUNK_MAX_CHARS or not any(
            line.startswith(POINT_MARKERS) for line in rule.text.splitlines()[1:]
        )


@given(articles=articles_2024, data=st.data())
def test_a_2024_edition_is_split_whole_in_order_and_at_points(
    articles: list[list[list[str]]], data: st.DataObject
) -> None:
    document = synthetic_2024(articles)
    pages = document.pages(page_2024, data.draw(page_cuts(document)))

    assert_whole_in_order_and_split_at_points(split_edition(EDITION, pages), document)


@given(articles=articles_2026, data=st.data())
def test_a_2026_edition_is_split_whole_in_order_and_at_points(
    articles: list[list[tuple[list[str], list[list[str]]]]], data: st.DataObject
) -> None:
    document = synthetic_2026(articles)
    pages = document.pages(page_2026, data.draw(page_cuts(document)))

    assert_whole_in_order_and_split_at_points(split_edition(SECTION_B, pages), document)


def published(season: int, issue: int, issue_date: date, revision: int = 1) -> RuleEdition:
    return replace(EDITION, season=season, issue=issue, revision=revision, issue_date=issue_date)


ISSUE_5 = published(2024, 5, date(2024, 2, 28))
ISSUE_6_V1 = published(2024, 6, date(2024, 4, 30))
ISSUE_6_V2 = published(2024, 6, date(2024, 4, 30), revision=2)
ISSUE_7 = published(2024, 7, date(2024, 7, 31))
NEXT_SEASON_ISSUE_1 = published(2025, 1, date(2024, 7, 31))
PUBLISHED = (ISSUE_7, NEXT_SEASON_ISSUE_1, ISSUE_6_V2, ISSUE_5, ISSUE_6_V1)


def race_on(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 13, tzinfo=UTC)


@pytest.mark.parametrize(
    ("race_day", "in_force"),
    [
        (date(2024, 3, 2), ISSUE_5),
        (date(2024, 5, 5), ISSUE_6_V2),
        (date(2024, 7, 30), ISSUE_6_V2),
        (date(2024, 7, 31), ISSUE_7),
        (date(2024, 12, 8), ISSUE_7),
    ],
    ids=["first race", "the later revision of a tie", "the day before", "the day of", "last race"],
)
def test_the_edition_in_force_is_the_season_s_latest_published_by_the_race(
    race_day: date, in_force: RuleEdition
) -> None:
    assert edition_in_force(PUBLISHED, 2024, race_on(race_day)) == in_force


def test_next_season_s_issue_published_during_this_one_is_never_in_force() -> None:
    assert edition_in_force((ISSUE_6_V1, NEXT_SEASON_ISSUE_1), 2024, race_on(date(2024, 9, 1))) == (
        ISSUE_6_V1
    )


def test_a_race_before_its_season_s_first_issue_has_no_edition() -> None:
    assert edition_in_force(PUBLISHED, 2024, race_on(date(2024, 2, 27))) is None
    assert edition_in_force(PUBLISHED, 2023, race_on(date(2023, 11, 26))) is None


def test_a_later_issue_outranks_an_earlier_one_published_the_same_day() -> None:
    same_day = published(2024, 8, date(2024, 7, 31))

    assert edition_in_force((same_day, ISSUE_7), 2024, race_on(date(2024, 8, 1))) == same_day


def test_the_latest_edition_of_a_season_is_its_last_published() -> None:
    assert latest_edition(PUBLISHED, 2024) == ISSUE_7
    assert latest_edition(PUBLISHED, 2025) == NEXT_SEASON_ISSUE_1
    assert latest_edition(PUBLISHED, 2023) is None


def test_the_race_s_day_is_its_day_in_utc() -> None:
    late_on_the_issue_day = datetime(2024, 7, 31, 2, tzinfo=UTC)
    same_instant_elsewhere = late_on_the_issue_day.astimezone(timezone(timedelta(hours=-5)))

    assert edition_in_force(PUBLISHED, 2024, late_on_the_issue_day) == ISSUE_7
    assert edition_in_force(PUBLISHED, 2024, same_instant_elsewhere) == ISSUE_7
