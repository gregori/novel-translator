"""Recurring reviewer substitutions suggested as translation-bible entries."""

from collections import defaultdict
from dataclasses import dataclass

from novel_translator.application.metrics import measure_approved, run_identity
from novel_translator.domain.errors import NovelTranslatorError
from novel_translator.infrastructure.workspace import Workspace

DEFAULT_MIN_CHAPTERS = 3


@dataclass(frozen=True, slots=True)
class BibleCandidatesInput:
    """Select the novel and how many chapters make a substitution recur."""

    novel: str
    min_chapters: int = DEFAULT_MIN_CHAPTERS


@dataclass(frozen=True, slots=True)
class BibleCandidate:
    """A substitution repeated across chapters, for human consideration."""

    draft: str
    approved: str
    chapters: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class MetricsIssue:
    """An approved run that could not be measured."""

    run_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class BibleCandidatesResult:
    """Candidates plus the runs measured and those that degraded."""

    candidates: tuple[BibleCandidate, ...]
    measured_runs: int
    issues: tuple[MetricsIssue, ...]


class ListBibleCandidates:
    """Find substitutions recurring across a novel's approved chapters."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace

    def execute(self, request: BibleCandidatesInput) -> BibleCandidatesResult:
        """Measure every approved run of the novel and group substitutions."""
        chapters: dict[tuple[str, str], set[int]] = defaultdict(set)
        issues: list[MetricsIssue] = []
        measured = 0
        approvals = self._workspace.approvals.current_approvals()
        for run_id, approval in sorted(approvals.items()):
            try:
                identity = run_identity(self._workspace, run_id)
                if identity.novel != request.novel:
                    continue
                result = measure_approved(self._workspace, run_id, approval)
            except NovelTranslatorError as error:
                issues.append(MetricsIssue(run_id, str(error)))
                continue
            measured += 1
            for item in result.signals.substitutions:
                chapters[(item.draft, item.approved)].add(identity.chapter)
        candidates = sorted(
            (
                BibleCandidate(draft, approved, tuple(sorted(found)))
                for (draft, approved), found in chapters.items()
                if len(found) >= request.min_chapters
            ),
            key=lambda c: (-len(c.chapters), c.draft, c.approved),
        )
        return BibleCandidatesResult(
            tuple(candidates), measured, tuple(issues)
        )
