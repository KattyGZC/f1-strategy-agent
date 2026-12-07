import asyncio
from io import BytesIO
from typing import Protocol

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from f1_strategy.domain.rules import RuleEdition


class PdfTextError(Exception):
    pass


class EditionContents(Protocol):
    async def content(self, edition: RuleEdition) -> bytes | None: ...


class StoredEditionPages:
    """The pages of an edition as `make ingest-rules` stored it."""

    def __init__(self, contents: EditionContents) -> None:
        self._contents = contents

    async def pages(self, edition: RuleEdition) -> tuple[str, ...] | None:
        content = await self._contents.content(edition)
        if content is None:
            return None
        return await asyncio.to_thread(page_texts, content)


def page_texts(content: bytes) -> tuple[str, ...]:
    """The text of each page in order; CPU-bound, so a coroutine runs it in a thread."""
    try:
        return tuple(page.extract_text() for page in PdfReader(BytesIO(content)).pages)
    except PyPdfError as error:
        raise PdfTextError(f"the PDF's text cannot be extracted: {error}") from error
