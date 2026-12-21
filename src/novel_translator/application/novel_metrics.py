"""Editorial metrics aggregated across a novel's approved runs."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import mean, median

from novel_translator.application.metrics import (
    ChapterEditMetricsResult,
    measure_approved,
    run_identity,
)
from novel_translator.domain.errors import NovelTranslatorError
from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.workspace import Workspace


@dataclass(frozen=True, slots=True)
class MetricsIssue:
    """An approved run that could not be measured."""

    run_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class NovelMeasurements:
    """Every measurable approved run of a novel, plus degraded runs."""

    results: tuple[ChapterEditMetricsResult, ...]
    issues: tuple[MetricsIssue, ...]


def measure_novel(
    workspace: Workspace, identities: frozenset[str]
) -> NovelMeasurements:
    """Measure each approved run of a novel, reading approvals once.

    Args:
        workspace: Workspace holding the runs.
        identities: Novel identifiers, current and historical, that the
            runs may record.

    Returns:
        Results ordered by chapter and translation time, and one issue per
        approved run that could not be measured.
    """
    results: list[ChapterEditMetricsResult] = []
    issues: list[MetricsIssue] = []
    approvals = workspace.approvals.current_approvals()
    for run_id, approval in sorted(approvals.items()):
        try:
            if run_identity(workspace, run_id).novel not in identities:
                continue
            results.append(measure_approved(workspace, run_id, approval))
        except NovelTranslatorError as error:
            issues.append(MetricsIssue(run_id, str(error)))
    results.sort(key=lambda r: (r.identity.chapter, r.translated_at))
    return NovelMeasurements(tuple(results), tuple(issues))


@dataclass(frozen=True, slots=True)
class MetricsGroup:
    """Summary statistics for a set of approved runs."""

    model: str | None
    prompt_version: str | None
    runs: int
    mean_edit_rate: float
    median_edit_rate: float
    terms_in_source: int
    draft_term_adherence: float | None
    median_seconds_to_approval: float


def summarize(
    results: tuple[ChapterEditMetricsResult, ...],
    model: str | None = None,
    prompt_version: str | None = None,
) -> MetricsGroup:
    """Summarize non-empty results; term adherence pools all terms."""
    rates = [r.counts.edit_rate for r in results]
    terms = [t for r in results for t in r.signals.terms]
    adherent = sum(t.in_draft for t in terms)
    return MetricsGroup(
        model=model,
        prompt_version=prompt_version,
        runs=len(results),
        mean_edit_rate=mean(rates),
        median_edit_rate=median(rates),
        terms_in_source=len(terms),
        draft_term_adherence=adherent / len(terms) if terms else None,
        median_seconds_to_approval=median(
            r.seconds_to_approval for r in results
        ),
    )


@dataclass(frozen=True, slots=True)
class NovelMetricsInput:
    """Select the novel to summarize."""

    novel: str


@dataclass(frozen=True, slots=True)
class NovelMetricsResult:
    """Overall and per model/prompt summaries plus per-run metrics."""

    overall: MetricsGroup | None
    groups: tuple[MetricsGroup, ...]
    chapters: tuple[ChapterEditMetricsResult, ...]
    issues: tuple[MetricsIssue, ...]


class NovelMetrics:
    """Aggregate edit metrics by novel and by model and prompt version."""

    def __init__(self, registry: NovelRegistry, workspace: Workspace) -> None:
        self._registry = registry
        self._workspace = workspace

    def execute(self, request: NovelMetricsInput) -> NovelMetricsResult:
        """Measure the novel's approved runs and summarize them."""
        measured = measure_novel(
            self._workspace, self._registry.run_identities(request.novel)
        )
        by_setup: dict[tuple[str, str], list[ChapterEditMetricsResult]]
        by_setup = defaultdict(list)
        for result in measured.results:
            by_setup[(result.model, result.prompt_version)].append(result)
        groups = tuple(
            summarize(tuple(items), model, prompt)
            for (model, prompt), items in sorted(by_setup.items())
        )
        return NovelMetricsResult(
            overall=summarize(measured.results) if measured.results else None,
            groups=groups,
            chapters=measured.results,
            issues=measured.issues,
        )
