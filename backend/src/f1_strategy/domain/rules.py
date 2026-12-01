import hashlib
from dataclasses import dataclass
from datetime import date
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
