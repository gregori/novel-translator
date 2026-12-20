"""Editorial metrics derived from immutable, hash-verified artifacts."""

from dataclasses import dataclass
from datetime import datetime
from typing import cast

from novel_translator.application.approve import resolve_artifact
from novel_translator.domain.bible_signals import (
    BibleSignals,
    compute_bible_signals,
)
from novel_translator.domain.edit_metrics import (
    METRICS_VERSION,
    EditCounts,
    compute_edit_counts,
)
from novel_translator.domain.errors import ApprovalRequired, IntegrityError
from novel_translator.domain.models import (
    ArtifactKind,
    ChapterIdentity,
    EditorialApproval,
    RevisionParentKind,
)
from novel_translator.domain.translation import TranslationBible
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text


@dataclass(frozen=True, slots=True)
class ChapterEditMetricsInput:
    """Select the run whose approved artifact is measured."""

    run_id: str


@dataclass(frozen=True, slots=True)
class ChapterEditMetricsResult:
    """Edit metrics and the exact provenance they were computed from."""

    metrics_version: int
    run_id: str
    identity: ChapterIdentity
    provider: str
    model: str
    prompt_version: str
    bible_version: str | None
    bible_hash: str
    source_hash: str
    draft_hash: str
    approved_kind: ArtifactKind
    approved_id: str | None
    approved_hash: str
    counts: EditCounts
    signals: BibleSignals
    revision_count: int
    translated_at: str
    approved_at: str
    seconds_to_approval: float


@dataclass(frozen=True, slots=True)
class _RunSummary:
    identity: ChapterIdentity
    provider: str
    model: str
    prompt_version: str
    bible_version: str | None
    bible_hash: str
    source_hash: str
    timestamp: str


def _text(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise IntegrityError(f"Run metadata field '{key}' is invalid.")
    return value


def _run_summary(workspace: Workspace, run_id: str) -> _RunSummary:
    data = workspace.reader.inspect_run(run_id)
    identity = data.get("identity")
    if not isinstance(identity, dict):
        raise IntegrityError("Run identity is invalid.")
    identity_data = cast(dict[str, object], identity)
    chapter = identity_data.get("chapter")
    if type(chapter) is not int or chapter < 1:
        raise IntegrityError("Run identity is invalid.")
    bible_version = data.get("bible_version")
    return _RunSummary(
        identity=ChapterIdentity(_text(identity_data, "novel"), chapter),
        provider=_text(data, "provider"),
        model=_text(data, "model"),
        prompt_version=_text(data, "prompt_version"),
        bible_version=bible_version
        if isinstance(bible_version, str)
        else None,
        bible_hash=_text(data, "bible_hash"),
        source_hash=_text(data, "source_hash"),
        timestamp=_text(data, "timestamp"),
    )


def _verified_bible_and_source(
    workspace: Workspace, run_id: str, summary: _RunSummary
) -> tuple[TranslationBible, str]:
    """Read the run's bible snapshot and source, verifying both hashes."""
    bible = workspace.reader.bible(run_id)
    if sha256_text(bible.model_dump_json()) != summary.bible_hash:
        raise IntegrityError("Run bible integrity check failed.")
    source = workspace.reader.source(run_id)
    if sha256_text(source) != summary.source_hash:
        raise IntegrityError("Run source integrity check failed.")
    return bible, source


def _revision_count(
    workspace: Workspace, run_id: str, revision_id: str | None
) -> int:
    """Count revisions on the parent chain ending at the approved one."""
    records = {
        r.revision_id: r for r in workspace.revisions.revision_records(run_id)
    }
    count = 0
    current = revision_id
    while current is not None:
        if current not in records or count > len(records):
            raise IntegrityError("Revision parent chain is invalid.")
        count += 1
        parent = records[current].parent
        current = (
            parent.revision_id
            if parent.kind is RevisionParentKind.REVISION
            else None
        )
    return count


def _seconds_between(start: str, end: str) -> float:
    try:
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    except (TypeError, ValueError) as error:
        raise IntegrityError(
            "Run or approval timestamp is invalid."
        ) from error
    return delta.total_seconds()


def run_identity(workspace: Workspace, run_id: str) -> ChapterIdentity:
    """Return the validated novel and chapter identity of a run."""
    return _run_summary(workspace, run_id).identity


def verified_run_inputs(
    workspace: Workspace, run_id: str
) -> tuple[ChapterIdentity, TranslationBible, str]:
    """Return a run's identity, bible snapshot and source, hash-verified."""
    summary = _run_summary(workspace, run_id)
    bible, source = _verified_bible_and_source(workspace, run_id, summary)
    return summary.identity, bible, source


def measure_approved(
    workspace: Workspace, run_id: str, approval: EditorialApproval
) -> ChapterEditMetricsResult:
    """Measure a run against one current approval, verifying every input.

    Args:
        workspace: Workspace holding the run.
        run_id: Run to measure.
        approval: The run's current approval.

    Returns:
        Metrics with the exact provenance they were computed from.
    """
    approved = resolve_artifact(workspace, run_id, approval.artifact_id)
    if (
        approved.kind is not approval.artifact_kind
        or approved.content_hash != approval.content_hash
    ):
        raise IntegrityError("Approved artifact integrity check failed.")
    draft = workspace.runs.generated_draft(run_id)
    summary = _run_summary(workspace, run_id)
    bible, source = _verified_bible_and_source(workspace, run_id, summary)
    return ChapterEditMetricsResult(
        metrics_version=METRICS_VERSION,
        run_id=run_id,
        identity=summary.identity,
        provider=summary.provider,
        model=summary.model,
        prompt_version=summary.prompt_version,
        bible_version=summary.bible_version,
        bible_hash=summary.bible_hash,
        source_hash=summary.source_hash,
        draft_hash=draft.content_hash,
        approved_kind=approved.kind,
        approved_id=approved.artifact_id,
        approved_hash=approved.content_hash,
        counts=compute_edit_counts(draft.content, approved.content),
        signals=compute_bible_signals(
            bible, source, draft.content, approved.content
        ),
        revision_count=_revision_count(
            workspace, run_id, approved.artifact_id
        ),
        translated_at=summary.timestamp,
        approved_at=approval.timestamp,
        seconds_to_approval=_seconds_between(
            summary.timestamp, approval.timestamp
        ),
    )


class ChapterEditMetrics:
    """Measure edits from a run's generated draft to its approved artifact."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace

    def execute(
        self, request: ChapterEditMetricsInput
    ) -> ChapterEditMetricsResult:
        """Compute metrics for the run's current approved artifact."""
        approval = self._workspace.approvals.current_approval(request.run_id)
        if approval is None:
            raise ApprovalRequired("The run has no approved artifact.")
        return measure_approved(self._workspace, request.run_id, approval)
