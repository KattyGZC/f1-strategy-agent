import pytest

from f1_strategy.adapters.pdf_text import PdfTextError, page_texts
from tests.pdf_files import pdf_with_pages


def test_each_page_gives_its_lines_in_order() -> None:
    content = pdf_with_pages(("55) SAFETY CAR", "55.1 The safety car (SC)"), ("Issue 7",))

    assert page_texts(content) == ("55) SAFETY CAR\n55.1 The safety car (SC)", "Issue 7")


def test_bytes_that_are_not_a_pdf_name_the_failure() -> None:
    with pytest.raises(PdfTextError, match=r"^the PDF's text cannot be extracted: "):
        page_texts(b"not a pdf")
