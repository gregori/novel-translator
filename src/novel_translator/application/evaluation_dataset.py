"""Evaluation dataset of approved runs with texts, metrics and hashes."""

from dataclasses import dataclass

from novel_translator.application.approve import resolve_artifact
from novel_translator.application.metrics import ChapterEditMetricsResult
from novel_translator.application.novel_metrics import (
    MetricsIssue,
    measure_novel,
)
from novel_translator.domain.errors import IntegrityError, NovelTranslatorError
from novel_translator.infrastructure.catalog import NovelRegistry
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.shared.utils import sha256_text

DATASET_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class EvaluationRecord:
    """One approved run: its texts and the metrics computed from them."""

    schema_version: int
    metrics: ChapterEditMetricsResult
    source: str
    draft: str
    approved: str


@dataclass(frozen=True, slots=True)
class EvaluationDatasetInput:
    """Select the novel whose approved runs are exported."""

    novel: str


@dataclass(frozen=True, slots=True)
class EvaluationDatasetResult:
    """Records ordered by chapter, plus runs that could not be exported."""

    records: tuple[EvaluationRecord, ...]
    issues: tuple[MetricsIssue, ...]


def _record(
    workspace: Workspace, metrics: ChapterEditMetricsResult
) -> EvaluationRecord:
    """Read the measured texts again and require the measured hashes."""
    run_id = metrics.run_id
    source = workspace.reader.source(run_id)
    draft = workspace.runs.generated_draft(run_id).content
    approved = resolve_artifact(workspace, run_id, metrics.approved_id).content
    if (
        sha256_text(source) != metrics.source_hash
        or sha256_text(draft) != metrics.draft_hash
        or sha256_text(approved) != metrics.approved_hash
    ):
        raise IntegrityError("Run texts changed while exporting.")
    return EvaluationRecord(
        DATASET_SCHEMA_VERSION, metrics, source, draft, approved
    )


class ExportEvaluationDataset:
    """Build one evaluation record per approved, measurable run."""

    def __init__(self, registry: NovelRegistry, workspace: Workspace) -> None:
        self._registry = registry
        self._workspace = workspace

    def execute(
        self, request: EvaluationDatasetInput
    ) -> EvaluationDatasetResult:
        """Measure the novel's approved runs and attach their texts."""
        measured = measure_novel(
            self._workspace, self._registry.run_identities(request.novel)
        )
        records: list[EvaluationRecord] = []
        issues = list(measured.issues)
        for metrics in measured.results:
            try:
                records.append(_record(self._workspace, metrics))
            except NovelTranslatorError as error:
                issues.append(MetricsIssue(metrics.run_id, str(error)))
        return EvaluationDatasetResult(tuple(records), tuple(issues))
