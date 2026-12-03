from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError


class PdfTextError(Exception):
    pass


def page_texts(content: bytes) -> tuple[str, ...]:
    """The text of each page in order; CPU-bound, so a coroutine runs it in a thread."""
    try:
        return tuple(page.extract_text() for page in PdfReader(BytesIO(content)).pages)
    except PyPdfError as error:
        raise PdfTextError(f"the PDF's text cannot be extracted: {error}") from error
