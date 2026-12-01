from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter

from f1_strategy.domain.rules import RuleEdition, RulesDocument

RULES_MANIFEST = Path(__file__).with_name("rules_manifest.json")
FIA_HOST = "www.fia.com"


def _on_fia(url: HttpUrl) -> HttpUrl:
    if url.scheme != "https" or url.host != FIA_HOST:
        raise ValueError(f"an edition is downloaded from https://{FIA_HOST} only, got {url}")
    return url


class _Edition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    season: int = Field(gt=0)
    document: RulesDocument
    issue: int = Field(gt=0)
    revision: int = Field(gt=0)
    issue_date: date
    url: Annotated[HttpUrl, AfterValidator(_on_fia)]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    def edition(self) -> RuleEdition:
        return RuleEdition(
            season=self.season,
            document=self.document,
            issue=self.issue,
            revision=self.revision,
            issue_date=self.issue_date,
            url=str(self.url),
            sha256=self.sha256,
        )


_MANIFEST = TypeAdapter(list[_Edition])


class RulesManifestError(ValueError):
    pass


def load_rules_manifest(path: Path = RULES_MANIFEST) -> tuple[RuleEdition, ...]:
    editions = tuple(entry.edition() for entry in _MANIFEST.validate_json(path.read_bytes()))
    keys = [edition.key for edition in editions]
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        raise RulesManifestError(f"{path.name} lists an edition more than once: {repeated}")
    return editions
