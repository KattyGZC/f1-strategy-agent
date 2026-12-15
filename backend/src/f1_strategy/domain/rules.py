import hashlib
import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum


class RulesDocument(StrEnum):
    SPORTING = "sporting"
    SPORTING_SECTION_B = "sporting_section_b"


@dataclass(frozen=True)
class RuleEdition:
    """One issue of the regulations as the FIA published it; `issue_date` is the date printed
    on the document, which the FIA's listing sometimes uploads days later (ADR 0024)."""

    season: int
    document: RulesDocument
    issue: int
    revision: int
    issue_date: date
    url: str
    sha256: str

    @property
    def key(self) -> str:
        return f"{self.season}:{self.document}:{self.issue}:{self.revision}"

    def differs_from(self, content: bytes) -> bool:
        return hashlib.sha256(content).hexdigest() != self.sha256


CHUNKER_VERSION = "2"
RULE_CHUNK_MAX_CHARS = 3000
PAGE_HEADER_MAX_LINES = 8

# 2023's Issues 5 and 6 print "issue 5" and "issue 6" in their page headers, and Issues 7
# and 8 print "issue 7" and "issue 8" from their first appendix on.
_PAGE_HEADER_END = re.compile(r"\bissue \d+$", re.IGNORECASE)
_APPENDIX = re.compile(r"APPENDIX\b")
_STARTS_A_RULE = re.compile(r"$|[A-Z\d(\"\u201c]|[a-z][.)]\s+[A-Z\"\u201c]")
_POINT = re.compile(r"(?:[a-z]|[ivx]{2,4})[.)]\s")


class RulesFormatError(ValueError):
    pass


@dataclass(frozen=True)
class RuleChunk:
    """A numbered rule of an edition, or one part of a rule too long to embed whole, split at
    its points. A heading's text before its first numbered rule is a chunk with the heading's
    number. `page` is the 1-based page of the PDF where the chunk starts."""

    number: str
    part: int
    title: str
    page: int
    text: str

    @property
    def embedding_input(self) -> str:
        """The article's title gives a rule's text its subject: "55.3 The car will be used"
        is about the safety car only under "SAFETY CAR"."""
        return f"{self.title}\n{self.text}"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.embedding_input.encode()).hexdigest()


@dataclass(frozen=True)
class _Numbering:
    prefix: str
    article: re.Pattern[str]
    numbered: re.Pattern[str]
    rule_depth: int

    def label(self, number: tuple[int, ...]) -> str:
        return self.prefix + ".".join(str(level) for level in number)


_NUMBERINGS = {
    RulesDocument.SPORTING: _Numbering(
        prefix="",
        # 2023 Issues 6 to 8 and 2024 Issues 1 to 3 print "40 PRE-SPRINT AND PRE-RACE PARC
        # FERME" without its parenthesis. Such a heading is in capitals and, unlike its line
        # in the contents list, ends in no page number.
        article=re.compile(r"(\d{1,2})(?:\)|(?=\s+[^a-z]*[^a-z\d\s]$))\s+(.+)"),
        numbered=re.compile(r"([1-9]\d?\.\d{1,2})(?:\s+(.*))?"),
        rule_depth=2,
    ),
    # The contents list repeats each article's heading followed by its page.
    RulesDocument.SPORTING_SECTION_B: _Numbering(
        prefix="B",
        article=re.compile(r"ARTICLE B(\d{1,2}) ?: ?(.*\D)"),
        numbered=re.compile(r"B([1-9]\d?(?:\.\d{1,2}){1,2})(?:\s+(.*))?"),
        rule_depth=3,
    ),
}


@dataclass(frozen=True)
class _Line:
    page: int
    text: str


@dataclass
class _Rule:
    number: tuple[int, ...]
    title: str
    lines: list[_Line]


class _Reader:
    """Follows the numbering through the text. A number opens a rule only when it moves forward
    in the current article and reads like a heading, since a line wrap puts references at the
    start of a line too ("10.1 which", "40.6, the following", "B5.9 will be followed")."""

    def __init__(self, numbering: _Numbering) -> None:
        self._numbering = numbering
        self._position: tuple[int, ...] = (0,)
        self.rules: list[_Rule] = []

    def read(self, line: _Line) -> None:
        heading = self._heading(line.text)
        if heading is None:
            if self.rules:
                self.rules[-1].lines.append(line)
            return
        number, rest = heading
        self._position = number
        if len(number) < self._numbering.rule_depth:
            self.rules.append(_Rule(number, rest, []))
            return
        lines = [_Line(line.page, rest)] if rest else []
        self.rules.append(_Rule(number, self.rules[-1].title, lines))

    def _heading(self, text: str) -> tuple[tuple[int, ...], str] | None:
        article = self._numbering.article.fullmatch(text)
        if article is not None and int(article[1]) == self._position[0] + 1:
            return (int(article[1]),), article[2]
        numbered = self._numbering.numbered.fullmatch(text)
        if numbered is None:
            return None
        number = tuple(int(level) for level in numbered[1].split("."))
        rest = numbered[2] or ""
        return (number, rest) if self._moves_forward(number, rest) else None

    def _moves_forward(self, number: tuple[int, ...], rest: str) -> bool:
        return (
            number[0] == self._position[0]
            and number > self._position
            and _STARTS_A_RULE.match(rest) is not None
        )


def split_edition(edition: RuleEdition, pages: Sequence[str]) -> tuple[RuleChunk, ...]:
    """The numbered rules of an edition, from the text of each of its pages; the contents list
    before the first article and the appendices after the last are left out."""
    numbering = _NUMBERINGS[edition.document]
    reader = _Reader(numbering)
    for line in _body(edition, pages):
        if reader.rules and _APPENDIX.match(line.text):
            break
        reader.read(line)
    if not reader.rules:
        raise RulesFormatError(f"edition {edition.key} has no article numbered as its format")
    return tuple(chunk for rule in reader.rules for chunk in _chunks(rule, numbering))


def _body(edition: RuleEdition, pages: Sequence[str]) -> Iterator[_Line]:
    for page_number, page in enumerate(pages, start=1):
        lines = [unicodedata.normalize("NFKC", raw).strip() for raw in page.splitlines()]
        for text in _without_header(edition, page_number, [text for text in lines if text]):
            yield _Line(page_number, text)


def _without_header(edition: RuleEdition, page_number: int, lines: list[str]) -> list[str]:
    if not lines:
        return lines
    for index, text in enumerate(lines[:PAGE_HEADER_MAX_LINES]):
        if _PAGE_HEADER_END.search(text):
            return lines[index + 1 :]
    raise RulesFormatError(
        f"page {page_number} of edition {edition.key} has no page header ending in its issue"
    )


def _chunks(rule: _Rule, numbering: _Numbering) -> Iterator[RuleChunk]:
    for part, lines in enumerate(_parts(rule.lines), start=1):
        yield RuleChunk(
            number=numbering.label(rule.number),
            part=part,
            title=rule.title,
            page=lines[0].page,
            text=_text(lines),
        )


def _parts(lines: list[_Line]) -> list[list[_Line]]:
    parts: list[list[_Line]] = []
    for segment in _segments(lines):
        if not parts or len(_text(parts[-1] + segment)) > RULE_CHUNK_MAX_CHARS:
            parts.append([])
        parts[-1].extend(segment)
    return parts


def _segments(lines: list[_Line]) -> list[list[_Line]]:
    segments: list[list[_Line]] = []
    for line in lines:
        if not segments or _POINT.match(line.text):
            segments.append([])
        segments[-1].append(line)
    return segments


def _text(lines: list[_Line]) -> str:
    return "\n".join(line.text for line in lines)


def edition_in_force(
    editions: Iterable[RuleEdition], season: int, race_start: datetime
) -> RuleEdition | None:
    """The edition of the race's own season published last on or before the race's day, since
    the next season's first issue comes out during this one (ADR 0024); None before the season's
    first issue."""
    race_day = race_start.astimezone(UTC).date()
    published = (e for e in editions if e.season == season and e.issue_date <= race_day)
    return max(published, key=_publication_order, default=None)


def latest_edition(editions: Iterable[RuleEdition], season: int) -> RuleEdition | None:
    return max((e for e in editions if e.season == season), key=_publication_order, default=None)


def _publication_order(edition: RuleEdition) -> tuple[date, int, int]:
    return edition.issue_date, edition.issue, edition.revision
