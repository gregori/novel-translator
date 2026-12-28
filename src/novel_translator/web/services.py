"""Composition container wiring application use cases for the web adapter."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from novel_translator.application.approve import (
    ApproveArtifact,
    RevokeApproval,
)
from novel_translator.application.bundles import (
    ExportRunBundle,
    ImportRunBundle,
)
from novel_translator.application.catalog import (
    ChapterCatalog,
    DashboardCatalog,
    ListChapters,
    ListChaptersInput,
    ListDashboard,
    ResolveChapter,
)
from novel_translator.application.chapter_volume import CorrectVolume
from novel_translator.application.discovery import Discovery
from novel_translator.application.episode_batch import (
    EnqueueEpisodeBatch,
    ListKakuyomuEpisodes,
)
from novel_translator.application.export import (
    ExportArtifact,
    ListExportHistory,
    PreviewExport,
)
from novel_translator.application.inspect import ReadChapterForReview
from novel_translator.application.jobs import (
    EnqueueTranslation,
    GetTranslationJob,
    ListTranslationJobs,
    RequestJobCancellation,
    RetryTranslationJob,
)
from novel_translator.application.novel_metrics import NovelMetrics
from novel_translator.application.novel_settings import (
    ReadNovelSettings,
    UpdateNovelSettings,
)
from novel_translator.application.novels import RegisterNovel
from novel_translator.application.publish import PublishExport
from novel_translator.application.published_import import ImportPublishedText
from novel_translator.application.review import GetDiff, ListRevisions
from novel_translator.application.review_checks import (
    DismissFinding,
    ReviewChecks,
)
from novel_translator.application.review_evaluation import EvaluateReviewChecks
from novel_translator.application.review_versions import ReadReviewVersion
from novel_translator.application.site_title import RegisterSiteTitle
from novel_translator.application.working_copy import (
    CreateRevisionFromWorkingCopy,
    DiscardWorkingCopy,
    GetWorkingCopy,
    GetWorkingCopyDiff,
    SaveWorkingCopy,
    StartWorkingCopy,
)
from novel_translator.domain.discovery import DiscoveryCandidate
from novel_translator.domain.errors import NovelTranslatorError
from novel_translator.infrastructure.catalog import NovelRegistry


@dataclass(frozen=True, slots=True)
class Services:
    """Use cases and configuration shared by every web route."""

    registry: NovelRegistry
    discovery: Discovery
    list_dashboard: ListDashboard
    list_chapters: ListChapters
    resolve_chapter: ResolveChapter
    read_chapter_for_review: ReadChapterForReview
    list_revisions: ListRevisions
    novel_metrics: NovelMetrics
    evaluate_review: EvaluateReviewChecks
    get_diff: GetDiff
    approve_artifact: ApproveArtifact
    revoke_approval: RevokeApproval
    correct_volume: CorrectVolume
    export_artifact: ExportArtifact
    preview_export: PreviewExport
    list_export_history: ListExportHistory
    publish_export: PublishExport | None
    register_site_title: RegisterSiteTitle | None
    export_run_bundle: ExportRunBundle
    import_run_bundle: ImportRunBundle
    register_novel: RegisterNovel
    read_novel_settings: ReadNovelSettings
    update_novel_settings: UpdateNovelSettings
    get_working_copy: GetWorkingCopy
    read_review_version: ReadReviewVersion
    start_working_copy: StartWorkingCopy
    save_working_copy: SaveWorkingCopy
    discard_working_copy: DiscardWorkingCopy
    get_working_copy_diff: GetWorkingCopyDiff
    create_revision_from_working_copy: CreateRevisionFromWorkingCopy
    enqueue_translation: EnqueueTranslation
    get_translation_job: GetTranslationJob
    list_translation_jobs: ListTranslationJobs
    cancel_translation_job: RequestJobCancellation
    retry_translation_job: RetryTranslationJob
    list_episodes: ListKakuyomuEpisodes
    enqueue_episode_batch: EnqueueEpisodeBatch
    review_checks: ReviewChecks
    dismiss_finding: DismissFinding
    import_published: ImportPublishedText | None
    site_root: Path | None

    def discovery_registered(
        self, candidate: DiscoveryCandidate
    ) -> str | None:
        """Find an existing registration by stable identity or work URL."""
        for novel_id, config in self.registry.config.novels.items():
            if candidate.candidate_id in (novel_id, *config.run_aliases):
                return novel_id
            if config.title.casefold() == candidate.title.casefold():
                return novel_id
            if candidate.work_url:
                kakuyomu = (config.kakuyomu_episode_root or "").rstrip("/")
                syosetu = (config.syosetu_episode_root or "").rstrip("/")
                if candidate.work_url in (
                    kakuyomu.removesuffix("/episodes"),
                    syosetu,
                ):
                    return novel_id
        return None

    def dashboard(self) -> DashboardCatalog:
        """List novels and chapters across the catalog in one indexation."""
        return self.list_dashboard.execute()

    def chapter_catalog(self, novel: str) -> ChapterCatalog:
        """List aggregated chapters for one registered novel."""
        return self.list_chapters.execute(ListChaptersInput(novel))

    def novel_registered(self, novel: str) -> bool:
        """Report whether one novel identifier is registered."""
        return novel.strip() in self.registry.config.novels

    def novel_title(self, novel: str) -> str:
        """Return the configured display title for one novel."""
        return self.registry.novel(novel).title

    def export_destination(self, novel: str, chapter: int) -> Path:
        """Resolve the export destination inside the site checkout."""
        if self.site_root is None:
            raise NovelTranslatorError(
                "Server-side export is disabled on this host: "
                "no site checkout is configured. "
                "Download the approved Markdown and commit it manually."
            )
        return self.registry.export_destination(novel, chapter, self.site_root)

    def export_filename(self, novel: str, chapter: int) -> str:
        """Return the configured download filename without a checkout."""
        return self.registry.novel(novel).export.filename_template.format(
            chapter=chapter
        )
