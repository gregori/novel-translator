"""Resolve the previous chapter's English ending for translation context."""

from dataclasses import dataclass
from typing import cast

from novel_translator.application.approve import resolve_artifact
from novel_translator.domain.errors import IntegrityError, ValidationError
from novel_translator.domain.models import (
    ContextAbsence,
    EditorialApproval,
    EditorialArtifact,
    PreviousChapterProvenance,
)
from novel_translator.domain.translation import continuity_tail
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text

_COMPLETED = "draft_completed"


@dataclass(frozen=True, slots=True)
class PreviousChapterInput:
    """Select the chapter being translated and the novel's identities."""

    identities: frozenset[str]
    chapter: int


@dataclass(frozen=True, slots=True)
class PreviousChapterContext:
    """The previous chapter's ending and where it came from, or why not."""

    text: str
    run_id: str | None = None
    artifact: EditorialArtifact | None = None
    absence: ContextAbsence | None = None

    def provenance(self, chapter: int) -> PreviousChapterProvenance:
        """Describe this context for the run record of ``chapter``."""
        return PreviousChapterProvenance(
            chapter=chapter - 1,
            context_hash=sha256_text(self.text),
            run_id=self.run_id,
            artifact_kind=self.artifact.kind if self.artifact else None,
            artifact_id=self.artifact.artifact_id if self.artifact else None,
            artifact_hash=self.artifact.content_hash
            if self.artifact
            else None,
            absence=self.absence,
        )


@dataclass(frozen=True, slots=True)
class _Candidate:
    run_id: str
    timestamp: str


def _absent(
    reason: ContextAbsence, run_id: str | None = None
) -> PreviousChapterContext:
    return PreviousChapterContext("", run_id=run_id, absence=reason)


class ResolvePreviousChapter:
    """Pick the approved, else latest drafted, text of chapter ``N-1``."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace

    def execute(self, request: PreviousChapterInput) -> PreviousChapterContext:
        """Return the verified ending of the previous chapter, if any."""
        candidates = self._candidates(request.identities, request.chapter - 1)
        if not candidates:
            return _absent(ContextAbsence.NONE)
        approvals = self._workspace.approvals.current_approvals()
        approved = [c for c in candidates if c.run_id in approvals]
        if approved:
            run_id = max(
                approved, key=lambda c: approvals[c.run_id].timestamp
            ).run_id
        else:
            run_id = max(candidates, key=lambda c: c.timestamp).run_id
        try:
            artifact = self._artifact(run_id, approvals.get(run_id))
        except IntegrityError:
            return _absent(ContextAbsence.INTEGRITY, run_id)
        return PreviousChapterContext(
            continuity_tail(artifact.content), run_id, artifact
        )

    def _candidates(
        self, identities: frozenset[str], chapter: int
    ) -> list[_Candidate]:
        if chapter < 1:
            return []
        found: list[_Candidate] = []
        for run_id in self._workspace.reader.run_catalog().run_ids:
            try:
                data = self._workspace.reader.inspect_run(run_id)
            except ValidationError, IntegrityError:
                continue
            identity = data.get("identity")
            timestamp = data.get("timestamp")
            if not isinstance(identity, dict):
                continue
            identity_data = cast(dict[str, object], identity)
            if (
                identity_data.get("novel") in identities
                and identity_data.get("chapter") == chapter
                and data.get("status") == _COMPLETED
                and isinstance(timestamp, str)
            ):
                found.append(_Candidate(run_id, timestamp))
        return found

    def _artifact(
        self, run_id: str, approval: EditorialApproval | None
    ) -> EditorialArtifact:
        if approval is None:
            return self._workspace.runs.generated_draft(run_id)
        artifact = resolve_artifact(
            self._workspace, run_id, approval.artifact_id
        )
        if (
            artifact.kind is not approval.artifact_kind
            or artifact.content_hash != approval.content_hash
        ):
            raise IntegrityError("Approved artifact integrity check failed.")
        return artifact
