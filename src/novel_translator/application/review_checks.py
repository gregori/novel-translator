"""List deterministic review findings for one run's generated draft."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from novel_translator.application.bible_candidates import (
    DEFAULT_MIN_CHAPTERS,
    BibleCandidate,
    BibleCandidatesInput,
    ListBibleCandidates,
)
from novel_translator.application.metrics import verified_run_inputs
from novel_translator.domain.errors import ValidationError
from novel_translator.domain.models import ChapterIdentity, ReviewDismissal
from novel_translator.domain.review_checks import (
    CHECKS_VERSION,
    Finding,
    RecurringSubstitution,
    finding_target,
    run_checks,
)
from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text


def recurring_for(
    candidates: Sequence[BibleCandidate], chapter: int
) -> tuple[RecurringSubstitution, ...]:
    """Keep substitutions recurring in enough chapters other than this one.

    Args:
        candidates: Substitutions with every chapter they appeared in.
        chapter: Chapter under review, excluded from the count.

    Returns:
        Recurring substitutions, most frequent first.
    """
    return tuple(
        RecurringSubstitution(c.draft, c.approved)
        for c in candidates
        if len(set(c.chapters) - {chapter}) >= DEFAULT_MIN_CHAPTERS
    )


def all_substitutions(
    registry: NovelRegistry, workspace: Workspace, novel: str
) -> tuple[BibleCandidate, ...]:
    """Return every reviewer substitution of a novel with its chapters."""
    return (
        ListBibleCandidates(registry, workspace)
        .execute(BibleCandidatesInput(novel, 1))
        .candidates
    )


@dataclass(frozen=True, slots=True)
class ReviewChecksInput:
    """Select the run and, optionally, the editable text to check.

    Without ``text`` the run's verified generated draft is checked. With
    it, findings are suggestions about that text, such as a working copy.
    """

    run_id: str
    text: str | None = None


@dataclass(frozen=True, slots=True)
class ReviewChecksResult:
    """Findings and the exact artifact they refer to."""

    checks_version: int
    run_id: str
    identity: ChapterIdentity
    artifact_hash: str
    findings: tuple[Finding, ...]
    dismissed: int = 0


class ReviewChecks:
    """Check a generated draft against its bible, source and past reviews."""

    def __init__(self, registry: NovelRegistry, workspace: Workspace) -> None:
        self._registry = registry
        self._workspace = workspace

    def execute(self, request: ReviewChecksInput) -> ReviewChecksResult:
        """Verify the run's inputs by hash and list findings."""
        identity, bible, source = verified_run_inputs(
            self._workspace, request.run_id
        )
        if request.text is None:
            draft = self._workspace.runs.generated_draft(request.run_id)
            text, text_hash = draft.content, draft.content_hash
        else:
            text, text_hash = request.text, sha256_text(request.text)
        findings = run_checks(bible, source, text, self._recurring(identity))
        hidden = self._workspace.review_decisions.dismissed(request.run_id)
        visible = tuple(
            f for f in findings if (f.rule, finding_target(f)) not in hidden
        )
        return ReviewChecksResult(
            CHECKS_VERSION,
            request.run_id,
            identity,
            text_hash,
            visible,
            len(findings) - len(visible),
        )

    def _recurring(
        self, identity: ChapterIdentity
    ) -> tuple[RecurringSubstitution, ...]:
        novel = self._registry.novel_for_run(identity.novel)
        candidates = all_substitutions(self._registry, self._workspace, novel)
        return recurring_for(candidates, identity.chapter)


@dataclass(frozen=True, slots=True)
class DismissFindingInput:
    """Identify one finding of a run by rule and target."""

    run_id: str
    rule: str
    target: str


class DismissFinding:
    """Record that a reviewer does not want to see one finding again."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace

    def execute(self, request: DismissFindingInput) -> ReviewDismissal:
        """Append a dismissal after validating the run and the finding."""
        if not request.rule.strip() or not request.target:
            raise ValidationError("A finding needs a rule and a target.")
        self._workspace.reader.inspect_run(request.run_id)
        dismissal = ReviewDismissal(
            request.run_id,
            request.rule.strip(),
            request.target,
            CHECKS_VERSION,
            datetime.now(UTC).isoformat(),
        )
        self._workspace.review_decisions.append_dismissal(dismissal)
        return dismissal
