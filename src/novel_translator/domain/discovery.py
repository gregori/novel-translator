"""Versioned metadata contract for discovery imports, not story contents."""

import re
from datetime import date, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

SourceStatus = Literal["ongoing", "complete", "hiatus", "unknown"]
GapStatus = Literal["apparent", "verified", "none", "unknown"]
Decision = Literal["candidate", "recheck", "excluded"]
Priority = Literal["high", "medium", "low"]
Rights = Literal["unknown", "licensed", "permission_verified"]
KAKUYOMU_WORK = re.compile(r"https://kakuyomu\.jp/works/[0-9]{1,32}/?")
SYOSETU_WORK = re.compile(r"https://ncode\.syosetu\.com/n[0-9]+[a-z]+/?")


def canonical_work_url(value: str) -> str:
    """Accept only public work roots supported by the translator."""
    value = value.strip()
    if KAKUYOMU_WORK.fullmatch(value) or SYOSETU_WORK.fullmatch(value):
        return value.rstrip("/")
    raise ValueError("Use a canonical Kakuyomu or Syosetu work URL.")


class DiscoveryEvidence(BaseModel):
    """A link and its purpose, safe to render as a link."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str = Field(min_length=1, max_length=140)
    url: str = Field(min_length=1, max_length=2000)

    @field_validator("url")
    @classmethod
    def https_only(cls, value: str) -> str:
        if any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
            raise ValueError("Evidence URL contains invalid characters.")
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError("Evidence must use an HTTPS URL.")
        return value


class DiscoveryCandidate(BaseModel):
    """A research finding with explicit uncertainty and edition identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    candidate_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,119}$")
    title: str = Field(min_length=1, max_length=500)
    original_title: str | None = Field(default=None, max_length=500)
    author: str | None = Field(default=None, max_length=200)
    list_status: Literal["on_hold", "reading", "other"] = "other"
    edition: Literal["web_novel", "light_novel", "unknown"] = "unknown"
    work_url: str | None = None
    original_status: SourceStatus = "unknown"
    original_episodes: int | None = Field(default=None, ge=1)
    original_main_chapters: int | None = Field(default=None, ge=1)
    latest_translation: str | None = Field(default=None, max_length=160)
    latest_translation_date: date | None = None
    gap_status: GapStatus = "unknown"
    estimated_gap: int | None = Field(default=None, ge=0)
    rights_status: Rights = "unknown"
    decision: Decision = "recheck"
    priority: Priority = "low"
    synopsis: str = Field(default="", max_length=1800)
    notes: str = Field(default="", max_length=3000)
    checked_at: date
    evidence: list[DiscoveryEvidence] = Field(
        default_factory=list[DiscoveryEvidence], max_length=16
    )

    @field_validator("work_url")
    @classmethod
    def validate_work(cls, value: str | None) -> str | None:
        return canonical_work_url(value) if value is not None else None

    @model_validator(mode="after")
    def check_consistency(self) -> DiscoveryCandidate:
        if (
            self.original_episodes
            and self.original_main_chapters
            and self.original_main_chapters > self.original_episodes
        ):
            raise ValueError("Main chapters exceed original episodes.")
        if self.gap_status == "verified" and (
            self.estimated_gap is None or not self.evidence
        ):
            raise ValueError("A verified gap requires a count and evidence.")
        if self.gap_status == "none" and self.estimated_gap not in (None, 0):
            raise ValueError("No gap cannot have a positive estimate.")
        if self.gap_status == "unknown" and self.estimated_gap is not None:
            raise ValueError("An unknown gap cannot have a count.")
        return self

    @property
    def can_prepare(self) -> bool:
        return (
            self.edition == "web_novel"
            and self.work_url is not None
            and self.decision != "excluded"
            and self.rights_status != "licensed"
        )


class DiscoveryCatalog(BaseModel):
    """An importable, dated batch of discovery results."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1]
    generated_at: datetime
    candidates: list[DiscoveryCandidate] = Field(max_length=5000)

    @model_validator(mode="after")
    def check_identity(self) -> DiscoveryCatalog:
        if self.generated_at.utcoffset() is None:
            raise ValueError("generated_at must include a timezone.")
        ids: set[str] = set()
        works: set[str] = set()
        for candidate in self.candidates:
            if candidate.candidate_id in ids:
                raise ValueError("Duplicate candidate id.")
            ids.add(candidate.candidate_id)
            if candidate.work_url:
                if candidate.work_url in works:
                    raise ValueError("Duplicate canonical work URL.")
                works.add(candidate.work_url)
        return self
