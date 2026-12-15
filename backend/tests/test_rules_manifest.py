import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from f1_strategy.adapters.rules_manifest import RulesManifestError, load_rules_manifest
from f1_strategy.domain.rules import RuleEdition, RulesDocument

ENTRY: dict[str, object] = {
    "season": 2024,
    "document": "sporting",
    "issue": 1,
    "revision": 1,
    "issue_date": "2023-09-26",
    "url": "https://www.fia.com/sites/default/files/issue_1.pdf",
    "sha256": "b" * 64,
}


def write(tmp_path: Path, entries: list[dict[str, object]]) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def test_an_entry_becomes_an_edition(tmp_path: Path) -> None:
    assert load_rules_manifest(write(tmp_path, [ENTRY])) == (
        RuleEdition(
            season=2024,
            document=RulesDocument.SPORTING,
            issue=1,
            revision=1,
            issue_date=date(2023, 9, 26),
            url="https://www.fia.com/sites/default/files/issue_1.pdf",
            sha256="b" * 64,
        ),
    )


def test_the_committed_manifest_lists_every_edition_of_2023_to_2026() -> None:
    editions = load_rules_manifest()

    assert Counter((edition.season, edition.document) for edition in editions) == {
        (2023, RulesDocument.SPORTING): 8,
        (2024, RulesDocument.SPORTING): 8,
        (2025, RulesDocument.SPORTING): 5,
        (2026, RulesDocument.SPORTING_SECTION_B): 9,
    }
    assert [edition.key for edition in editions if edition.revision > 1] == ["2024:sporting:6:2"]


def test_the_committed_manifest_dates_each_season_in_issue_order() -> None:
    editions = load_rules_manifest()

    for season in (2023, 2024, 2025, 2026):
        in_season = [edition for edition in editions if edition.season == season]
        by_issue = sorted(in_season, key=lambda edition: (edition.issue, edition.revision))
        assert [edition.issue_date for edition in by_issue] == sorted(
            edition.issue_date for edition in in_season
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sha256", "B" * 64),
        ("sha256", "b" * 63),
        ("url", "http://www.fia.com/sites/default/files/issue_1.pdf"),
        ("url", "https://fia.example/issue_1.pdf"),
        ("document", "technical"),
        ("issue", 0),
        ("revision", 0),
        ("issue_date", "2023-09-31"),
        ("published", "2023-09-26"),
    ],
)
def test_an_entry_outside_the_schema_is_refused(tmp_path: Path, field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        load_rules_manifest(write(tmp_path, [{**ENTRY, field: value}]))


def test_an_edition_listed_twice_is_refused_by_its_key(tmp_path: Path) -> None:
    other_file = {**ENTRY, "url": "https://www.fia.com/sites/default/files/copy.pdf"}

    with pytest.raises(RulesManifestError, match=r"more than once: \['2024:sporting:1:1'\]"):
        load_rules_manifest(write(tmp_path, [ENTRY, {**ENTRY, "issue": 2}, other_file]))
