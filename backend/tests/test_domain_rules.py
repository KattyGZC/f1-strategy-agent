import hashlib
from datetime import date

from f1_strategy.domain.rules import RuleEdition, RulesDocument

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


def test_an_edition_is_keyed_by_season_document_issue_and_revision() -> None:
    assert EDITION.key == "2024:sporting:6:2"


def test_content_with_the_manifest_hash_does_not_differ() -> None:
    assert not EDITION.differs_from(CONTENT)


def test_content_with_another_hash_differs() -> None:
    assert EDITION.differs_from(CONTENT + b" ")
