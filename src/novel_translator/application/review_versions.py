"""Select one reviewable version of a run: working copy, revision or draft."""

from dataclasses import dataclass

from novel_translator.application.working_copy import WorkingCopyRepository
from novel_translator.domain.errors import ValidationError
from novel_translator.infrastructure.workspace import Workspace

WORKING = "working"
DRAFT = "draft"


def newest_version(has_working_copy: bool, revision_count: int) -> str:
    """Name the newest version: working copy, else last revision, else draft.

    Args:
        has_working_copy: Whether the run has an active working copy.
        revision_count: How many immutable revisions the run has.

    Returns:
        ``working``, ``draft`` or the last revision's ordinal as text.
    """
    if has_working_copy:
        return WORKING
    return str(revision_count) if revision_count else DRAFT


@dataclass(frozen=True, slots=True)
class ReviewVersionInput:
    """Select a run and, optionally, one version; None means the newest."""

    run_id: str
    version: str | None = None


@dataclass(frozen=True, slots=True)
class ReviewVersion:
    """The verified text of one version and the key that names it."""

    key: str
    content: str


class ReadReviewVersion:
    """Read the text of one reviewable version of a run."""

    def __init__(
        self, workspace: Workspace, working_copies: WorkingCopyRepository
    ) -> None:
        self._workspace = workspace
        self._working_copies = working_copies

    def execute(self, request: ReviewVersionInput) -> ReviewVersion:
        """Return the selected version's content, verified by hash."""
        copy = self._working_copies.get_by_run(request.run_id)
        records = self._workspace.revisions.revision_records(request.run_id)
        key = request.version or newest_version(copy is not None, len(records))
        if key == WORKING:
            if copy is None:
                raise ValidationError(
                    "This run has no working copy anymore. Reload the chapter."
                )
            return ReviewVersion(key, copy.content)
        if key == DRAFT:
            draft = self._workspace.runs.generated_draft(request.run_id)
            return ReviewVersion(key, draft.content)
        if not key.isdigit() or not 1 <= int(key) <= len(records):
            raise ValidationError(f"Unknown version: {key}.")
        _, artifact = self._workspace.revisions.revision(
            request.run_id, records[int(key) - 1].revision_id
        )
        return ReviewVersion(key, artifact.content)
