"""Recurring reviewer substitutions suggested as translation-bible entries."""

from collections import defaultdict
from dataclasses import dataclass

from novel_translator.application.novel_metrics import (
    MetricsIssue,
    measure_novel,
)
from novel_translator.infrastructure.catalog import NovelRegistry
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
class BibleCandidatesResult:
    """Candidates plus the runs measured and those that degraded."""

    candidates: tuple[BibleCandidate, ...]
    measured_runs: int
    issues: tuple[MetricsIssue, ...]


class ListBibleCandidates:
    """Find substitutions recurring across a novel's approved chapters."""

    def __init__(self, registry: NovelRegistry, workspace: Workspace) -> None:
        self._registry = registry
        self._workspace = workspace

    def execute(self, request: BibleCandidatesInput) -> BibleCandidatesResult:
        """Measure every approved run of the novel and group substitutions."""
        chapters: dict[tuple[str, str], set[int]] = defaultdict(set)
        measured = measure_novel(
            self._workspace, self._registry.run_identities(request.novel)
        )
        for result in measured.results:
            for item in result.signals.substitutions:
                key = (item.draft, item.approved)
                chapters[key].add(result.identity.chapter)
        candidates = sorted(
            (
                BibleCandidate(draft, approved, tuple(sorted(found)))
                for (draft, approved), found in chapters.items()
                if len(found) >= request.min_chapters
            ),
            key=lambda c: (-len(c.chapters), c.draft, c.approved),
        )
        return BibleCandidatesResult(
            tuple(candidates), len(measured.results), measured.issues
        )
