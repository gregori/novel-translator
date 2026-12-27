"""Discovery import, review and metadata export use cases."""

import csv
import hashlib
import io
from dataclasses import dataclass
from typing import Protocol

import yaml

from novel_translator.domain.discovery import (
    Decision,
    DiscoveryCandidate,
    DiscoveryCatalog,
    Priority,
)
from novel_translator.domain.errors import ValidationError
from novel_translator.domain.translation import TranslationBible


class DiscoveryRepository(Protocol):
    def read(self) -> DiscoveryCatalog | None: ...
    def merge(self, incoming: DiscoveryCatalog) -> DiscoveryCatalog: ...


@dataclass(frozen=True, slots=True)
class DiscoveryFilter:
    query: str = ""
    decision: Decision | None = None
    priority: Priority | None = None


class Discovery:
    """Import metadata without performing registration or fetching content."""

    def __init__(self, repository: DiscoveryRepository) -> None:
        self.repository = repository

    def import_json(self, data: bytes) -> DiscoveryCatalog:
        try:
            incoming = DiscoveryCatalog.model_validate_json(data)
        except ValueError as error:
            raise ValidationError(
                f"Invalid discovery catalogue: {error}"
            ) from error
        return self.repository.merge(incoming)

    def catalog(self) -> DiscoveryCatalog | None:
        return self.repository.read()

    def list(self, criteria: DiscoveryFilter) -> list[DiscoveryCandidate]:
        return filter_catalogue(self.catalog(), criteria)

    def candidate(self, candidate_id: str) -> DiscoveryCandidate:
        catalogue = self.catalog()
        if catalogue is not None:
            for item in catalogue.candidates:
                if item.candidate_id == candidate_id:
                    return item
        raise ValidationError("Discovery candidate was not found.")


def filter_catalogue(
    catalogue: DiscoveryCatalog | None, criteria: DiscoveryFilter
) -> list[DiscoveryCandidate]:
    if catalogue is None:
        return []
    query = criteria.query.strip().casefold()
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(
        [
            item
            for item in catalogue.candidates
            if (
                criteria.decision is None or item.decision == criteria.decision
            )
            and (
                criteria.priority is None or item.priority == criteria.priority
            )
            and query
            in " ".join(
                [
                    item.title,
                    item.original_title or "",
                    item.author or "",
                    item.synopsis,
                    item.notes,
                ]
            ).casefold()
        ],
        key=lambda item: (order[item.priority], item.title.casefold()),
    )


def candidate_revision(candidate: DiscoveryCandidate) -> str:
    return hashlib.sha256(
        candidate.model_dump_json().encode("utf-8")
    ).hexdigest()


def draft_bible(candidate: DiscoveryCandidate) -> str:
    """Seed the existing validated schema; never invent names or a glossary."""
    bible = TranslationBible(
        title=candidate.title,
        honorific_rules=["Preserve meaningful Japanese honorifics."],
        naming_conventions=[
            "Confirm character names and readings against the original."
        ],
        style_instructions=[
            "Use natural English prose while preserving tone and meaning."
        ],
        version="discovery-draft-1",
    )
    return yaml.safe_dump(
        bible.model_dump(mode="json"), allow_unicode=True, sort_keys=False
    )


def _spreadsheet_safe(value: str) -> str:
    """Keep imported text from becoming formulas in spreadsheet programs."""
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + value
    return value


def export_csv(candidates: list[DiscoveryCandidate]) -> str:
    """Export readable CSV, including evidence, with spreadsheet-safe cells."""
    buffer = io.StringIO()
    columns = list(DiscoveryCandidate.model_fields)
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for item in candidates:
        row = item.model_dump(mode="json")
        row["evidence"] = " | ".join(
            f"{source.label}: {source.url}" for source in item.evidence
        )
        writer.writerow(
            {
                key: _spreadsheet_safe(str(value)) if value is not None else ""
                for key, value in row.items()
            }
        )
    return buffer.getvalue()
