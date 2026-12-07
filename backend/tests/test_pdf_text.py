import hashlib
from datetime import date

import pytest

from f1_strategy.adapters.pdf_text import PdfTextError, StoredEditionPages, page_texts
from f1_strategy.domain.rules import RuleEdition, RulesDocument
from tests.pdf_files import pdf_with_pages

CONTENT = pdf_with_pages(("55) SAFETY CAR", "55.1 The safety car (SC)"), ("Issue 7",))
EDITION = RuleEdition(
    season=2024,
    document=RulesDocument.SPORTING,
    issue=7,
    revision=1,
    issue_date=date(2024, 10, 17),
    url="https://www.fia.com/sites/default/files/issue_7.pdf",
    sha256=hashlib.sha256(CONTENT).hexdigest(),
)


class Contents:
    def __init__(self, stored: dict[str, bytes]) -> None:
        self._stored = stored

    async def content(self, edition: RuleEdition) -> bytes | None:
        return self._stored.get(edition.key)


def test_each_page_gives_its_lines_in_order() -> None:
    assert page_texts(CONTENT) == ("55) SAFETY CAR\n55.1 The safety car (SC)", "Issue 7")


def test_bytes_that_are_not_a_pdf_name_the_failure() -> None:
    with pytest.raises(PdfTextError, match=r"^the PDF's text cannot be extracted: "):
        page_texts(b"not a pdf")


@pytest.mark.anyio
async def test_a_stored_edition_gives_the_text_of_its_pages() -> None:
    pages = StoredEditionPages(Contents({EDITION.key: CONTENT}))

    assert await pages.pages(EDITION) == page_texts(CONTENT)


@pytest.mark.anyio
async def test_an_edition_not_stored_has_no_pages() -> None:
    assert await StoredEditionPages(Contents({})).pages(EDITION) is None
