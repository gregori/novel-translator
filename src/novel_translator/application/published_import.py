"""Bring chapters edited on the novels-site back as approved revisions."""

import difflib
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, cast

from novel_translator.application.approve import (
    ApproveArtifact,
    ArtifactApprovalInput,
    resolve_artifact,
)
from novel_translator.application.review import create_revision_from_artifact
from novel_translator.domain.errors import (
    IntegrityError,
    NovelTranslatorError,
)
from novel_translator.domain.models import (
    EditorialApproval,
    EditorialArtifact,
    RevisionKind,
)
from novel_translator.domain.published import published_body, same_text
from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text


class ImportOutcome(StrEnum):
    """What importing one published chapter did or would do."""

    UNCHANGED = "unchanged"
    ALREADY_IMPORTED = "already imported"
    WOULD_IMPORT = "would import"
    IMPORTED = "imported"


class PublishedSource(Protocol):
    """Read-only access to the chapters as published on the novels-site."""

    def revision(self, novel: str) -> str | None:
        """Return the commit that every read of one import uses."""
        ...

    def read(
        self, novel: str, chapter: int, revision: str | None
    ) -> str | None:
        """Return the published file at the revision, or None if absent."""
        ...

    def location(self, novel: str, chapter: int) -> str:
        """Describe where the chapter is published, for messages."""
        ...


@dataclass(frozen=True, slots=True)
class ImportPublishedInput:
    """Select the novel and optionally one chapter."""

    novel: str
    chapter: int | None = None
    dry_run: bool = False


@dataclass(frozen=True, slots=True)
class PublishedChapter:
    """The outcome for one chapter with a current approval."""

    chapter: int
    run_id: str
    outcome: ImportOutcome
    revision_id: str | None = None
    diff: str = ""
    approved_hash: str = ""


@dataclass(frozen=True, slots=True)
class ImportIssue:
    """A chapter or run that could not be compared or imported."""

    chapter: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class ImportPublishedResult:
    """Per-chapter outcomes and the issues that degraded independently."""

    chapters: tuple[PublishedChapter, ...]
    issues: tuple[ImportIssue, ...]


def import_revision_id(run_id: str, parent_hash: str, body: str) -> str:
    """Return the deterministic revision ID that makes imports idempotent."""
    return sha256_text(f"{run_id}:{parent_hash}:{sha256_text(body)}")[:32]


class ImportPublishedText:
    """Import published bodies that differ from the approved artifact."""

    def __init__(
        self,
        registry: NovelRegistry,
        workspace: Workspace,
        source: PublishedSource,
    ) -> None:
        self._registry = registry
        self._workspace = workspace
        self._source = source

    def execute(self, request: ImportPublishedInput) -> ImportPublishedResult:
        """Compare every approved chapter of the novel with the site."""
        candidates, issues = self._approved_by_chapter(request)
        revision = self._source.revision(request.novel) if candidates else None
        chapters: list[PublishedChapter] = []
        for chapter, approvals in sorted(candidates.items()):
            if len(approvals) > 1:
                runs = ", ".join(sorted(a.run_id[:8] for a in approvals))
                issues.append(
                    ImportIssue(
                        chapter,
                        f"several approved runs ({runs}); revoke all but one",
                    )
                )
                continue
            try:
                chapters.append(
                    self._chapter(request, revision, chapter, approvals[0])
                )
            except NovelTranslatorError as error:
                issues.append(ImportIssue(chapter, str(error)))
        return ImportPublishedResult(tuple(chapters), tuple(issues))

    def _approved_by_chapter(
        self, request: ImportPublishedInput
    ) -> tuple[dict[int, list[EditorialApproval]], list[ImportIssue]]:
        identities = self._registry.run_identities(request.novel)
        grouped: dict[int, list[EditorialApproval]] = defaultdict(list)
        issues: list[ImportIssue] = []
        approvals = self._workspace.approvals.current_approvals()
        for run_id, approval in approvals.items():
            try:
                run = self._workspace.reader.inspect_run(run_id)
            except NovelTranslatorError as error:
                issues.append(ImportIssue(None, f"run {run_id[:8]}: {error}"))
                continue
            identity = cast(dict[str, object], run["identity"])
            chapter = cast(int, identity["chapter"])
            if identity["novel"] not in identities:
                continue
            if request.chapter in (None, chapter):
                grouped[chapter].append(approval)
        return grouped, issues

    def _chapter(
        self,
        request: ImportPublishedInput,
        revision: str | None,
        chapter: int,
        approval: EditorialApproval,
    ) -> PublishedChapter:
        run_id = approval.run_id
        artifact = resolve_artifact(
            self._workspace, run_id, approval.artifact_id
        )
        if artifact.content_hash != approval.content_hash:
            raise IntegrityError("The approved artifact hash does not match.")
        body = self._published(request.novel, chapter, revision)
        if same_text(body, artifact.content):
            return PublishedChapter(
                chapter,
                run_id,
                ImportOutcome.UNCHANGED,
                approved_hash=artifact.content_hash,
            )
        revision_id = import_revision_id(run_id, artifact.content_hash, body)
        existing = {
            r.revision_id
            for r in self._workspace.revisions.revision_records(run_id)
        }
        if revision_id in existing:
            if not request.dry_run:
                self._approve(run_id, revision_id)
            outcome = ImportOutcome.ALREADY_IMPORTED
        elif request.dry_run:
            outcome = ImportOutcome.WOULD_IMPORT
        else:
            self._create(revision, run_id, artifact, body, revision_id)
            self._approve(run_id, revision_id)
            outcome = ImportOutcome.IMPORTED
        diff = _diff(artifact.content, body)
        return PublishedChapter(
            chapter, run_id, outcome, revision_id, diff, artifact.content_hash
        )

    def _published(
        self, novel: str, chapter: int, revision: str | None
    ) -> str:
        text = self._source.read(novel, chapter, revision)
        if text is None:
            where = self._source.location(novel, chapter)
            raise IntegrityError(f"Not published at {where}.")
        return published_body(text.replace("\r\n", "\n"))

    def _create(
        self,
        site_revision: str | None,
        run_id: str,
        artifact: EditorialArtifact,
        body: str,
        revision_id: str,
    ) -> None:
        note = "Imported from novels-site"
        if site_revision:
            note += f" at {site_revision[:12]}"
        create_revision_from_artifact(
            self._workspace,
            run_id,
            body,
            artifact.kind,
            artifact.artifact_id,
            artifact.content_hash,
            note,
            revision_id,
            RevisionKind.PUBLISHED_IMPORT,
        )

    def _approve(self, run_id: str, revision_id: str) -> None:
        current = self._workspace.approvals.current_approval(run_id)
        if current is None or current.artifact_id != revision_id:
            ApproveArtifact(self._workspace).execute(
                ArtifactApprovalInput(run_id, revision_id)
            )


def _diff(approved: str, published: str) -> str:
    lines = difflib.unified_diff(
        approved.strip("\n").splitlines(),
        published.splitlines(),
        fromfile="approved",
        tofile="published",
        lineterm="",
    )
    return "\n".join(lines)
