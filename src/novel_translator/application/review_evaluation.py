"""Measure review-check precision and coverage against approved chapters."""

from collections import Counter
from dataclasses import dataclass, field

from novel_translator.application.approve import resolve_artifact
from novel_translator.application.metrics import (
    ChapterEditMetricsResult,
    verified_run_inputs,
)
from novel_translator.application.novel_metrics import (
    MetricsIssue,
    measure_novel,
)
from novel_translator.application.review_checks import (
    all_substitutions,
    recurring_for,
)
from novel_translator.domain.errors import IntegrityError, NovelTranslatorError
from novel_translator.domain.review_checks import (
    CHECKS_VERSION,
    RecurringSubstitution,
    run_checks,
)
from novel_translator.domain.review_evaluation import (
    confirmed,
    edited_spans,
    overlaps,
)
from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.workspace import Workspace


@dataclass(frozen=True, slots=True)
class ReviewEvaluationInput:
    """Select the novel whose approved chapters are replayed."""

    novel: str


@dataclass(frozen=True, slots=True)
class RulePrecision:
    """How often one rule's findings matched the human review."""

    rule: str
    findings: int
    confirmed: int
    covered_edits: int
    dismissed: int = 0

    @property
    def precision(self) -> float | None:
        """Confirmed findings over all findings, if any."""
        return self.confirmed / self.findings if self.findings else None


@dataclass(frozen=True, slots=True)
class UncoveredEdit:
    """One human edit that no finding pointed at."""

    chapter: int
    run_id: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class ReviewEvaluationResult:
    """Per-rule precision, overall edit coverage and degraded runs."""

    checks_version: int
    runs: int
    edits: int
    covered_edits: int
    rules: tuple[RulePrecision, ...]
    issues: tuple[MetricsIssue, ...]
    uncovered: tuple[UncoveredEdit, ...] = ()

    @property
    def coverage(self) -> float | None:
        """Edits touched by some finding over all edits, if any."""
        return self.covered_edits / self.edits if self.edits else None


@dataclass(slots=True)
class _Tally:
    findings: Counter[str] = field(default_factory=Counter[str])
    confirmed: Counter[str] = field(default_factory=Counter[str])
    covered: Counter[str] = field(default_factory=Counter[str])
    dismissed: Counter[str] = field(default_factory=Counter[str])
    uncovered: list[UncoveredEdit] = field(default_factory=list[UncoveredEdit])
    edits: int = 0
    covered_edits: int = 0


class EvaluateReviewChecks:
    """Replay the checks on every approved run and compare with edits."""

    def __init__(self, registry: NovelRegistry, workspace: Workspace) -> None:
        self._registry = registry
        self._workspace = workspace

    def execute(
        self, request: ReviewEvaluationInput
    ) -> ReviewEvaluationResult:
        """Evaluate each rule, leaving each chapter out of its own history."""
        novel = request.novel.strip()
        measured = measure_novel(
            self._workspace, self._registry.run_identities(novel)
        )
        candidates = all_substitutions(self._registry, self._workspace, novel)
        tally = _Tally()
        issues = list(measured.issues)
        runs = 0
        for result in measured.results:
            try:
                self._replay(
                    result,
                    recurring_for(candidates, result.identity.chapter),
                    tally,
                )
            except NovelTranslatorError as error:
                issues.append(MetricsIssue(result.run_id, str(error)))
                continue
            runs += 1
        rules = tuple(
            RulePrecision(
                rule,
                tally.findings[rule],
                tally.confirmed[rule],
                tally.covered[rule],
                tally.dismissed[rule],
            )
            for rule in sorted(tally.findings | tally.dismissed)
        )
        return ReviewEvaluationResult(
            CHECKS_VERSION,
            runs,
            tally.edits,
            tally.covered_edits,
            rules,
            tuple(issues),
            tuple(tally.uncovered),
        )

    def _replay(
        self,
        result: ChapterEditMetricsResult,
        recurring: tuple[RecurringSubstitution, ...],
        tally: _Tally,
    ) -> None:
        _, bible, source = verified_run_inputs(self._workspace, result.run_id)
        draft = self._workspace.runs.generated_draft(result.run_id).content
        approved = resolve_artifact(
            self._workspace, result.run_id, result.approved_id
        )
        if approved.content_hash != result.approved_hash:
            raise IntegrityError("Approved artifact integrity check failed.")
        dismissed = self._workspace.review_decisions.dismissed(result.run_id)
        findings = run_checks(bible, source, draft, recurring)
        edits = edited_spans(draft, approved.content)
        for finding in findings:
            tally.findings[finding.rule] += 1
            if confirmed(finding, source, approved.content, edits):
                tally.confirmed[finding.rule] += 1
        tally.edits += len(edits)
        for edit in edits:
            hits = {f.rule for f in findings if overlaps(f, edit)}
            tally.covered.update(hits)
            tally.covered_edits += bool(hits)
            if not hits:
                tally.uncovered.append(
                    UncoveredEdit(
                        result.identity.chapter,
                        result.run_id,
                        draft[edit.start : edit.end],
                        edit.after,
                    )
                )
        tally.dismissed.update(rule for rule, _ in dismissed)
