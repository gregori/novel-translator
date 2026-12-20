"""List deterministic review findings for one run's generated draft."""

from collections.abc import Sequence
from dataclasses import dataclass

from novel_translator.application.bible_candidates import (
    DEFAULT_MIN_CHAPTERS,
    BibleCandidate,
    BibleCandidatesInput,
    ListBibleCandidates,
)
from novel_translator.application.metrics import verified_run_inputs
from novel_translator.domain.models import ChapterIdentity
from novel_translator.domain.review_checks import (
    CHECKS_VERSION,
    Finding,
    RecurringSubstitution,
    run_checks,
)
from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.workspace import Workspace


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
    """Select the run whose generated draft is checked."""

    run_id: str


@dataclass(frozen=True, slots=True)
class ReviewChecksResult:
    """Findings and the exact artifact they refer to."""

    checks_version: int
    run_id: str
    identity: ChapterIdentity
    artifact_hash: str
    findings: tuple[Finding, ...]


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
        draft = self._workspace.runs.generated_draft(request.run_id)
        return ReviewChecksResult(
            CHECKS_VERSION,
            request.run_id,
            identity,
            draft.content_hash,
            run_checks(
                bible, source, draft.content, self._recurring(identity)
            ),
        )

    def _recurring(
        self, identity: ChapterIdentity
    ) -> tuple[RecurringSubstitution, ...]:
        novel = self._registry.novel_for_run(identity.novel)
        candidates = all_substitutions(self._registry, self._workspace, novel)
        return recurring_for(candidates, identity.chapter)
