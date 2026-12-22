"""Kakuyomu episode listing and batch translation enqueueing."""

from collections import Counter
from dataclasses import dataclass
from typing import Final, Protocol

from novel_translator.application.catalog import (
    ListChapters,
    ListChaptersInput,
)
from novel_translator.application.jobs import (
    EnqueueTranslation,
    EnqueueTranslationInput,
    TranslationJobStore,
)
from novel_translator.domain.errors import ValidationError
from novel_translator.domain.jobs import JobSourceKind
from novel_translator.domain.kakuyomu import KakuyomuEpisode, chapter_number
from novel_translator.domain.models import ChapterState
from novel_translator.infrastructure.catalog import NovelRegistry

MAX_BATCH_CHAPTERS: Final[int] = 20


class TableOfContents(Protocol):
    """Port for reading a Kakuyomu work's table of contents."""

    def fetch(self, work_id: str) -> tuple[KakuyomuEpisode, ...]:
        """Return the work's episodes in reading order."""
        ...


@dataclass(frozen=True, slots=True)
class EpisodeEntry:
    """One listed episode with its local translation state."""

    chapter: int | None
    episode: KakuyomuEpisode
    state: ChapterState | None
    translated: bool
    queued: bool

    @property
    def translatable(self) -> bool:
        """Return whether a batch may enqueue this episode."""
        return (
            self.chapter is not None
            and not self.translated
            and not self.queued
        )


@dataclass(frozen=True, slots=True)
class ListEpisodesInput:
    """Select the registered novel whose Kakuyomu episodes are listed."""

    novel: str


class ListKakuyomuEpisodes:
    """List a novel's Kakuyomu episodes with local chapter state."""

    def __init__(
        self,
        registry: NovelRegistry,
        table_of_contents: TableOfContents,
        list_chapters: ListChapters,
        jobs: TranslationJobStore,
    ) -> None:
        self._registry = registry
        self._toc = table_of_contents
        self._list_chapters = list_chapters
        self._jobs = jobs

    def execute(self, request: ListEpisodesInput) -> tuple[EpisodeEntry, ...]:
        """Fetch the table of contents and attach chapter state."""
        novel = request.novel.strip()
        episodes = self._toc.fetch(self._registry.kakuyomu_work_id(novel))
        numbers = [chapter_number(e.title) for e in episodes]
        duplicated = sorted(
            n for n, k in Counter(n for n in numbers if n).items() if k > 1
        )
        if duplicated:
            raise ValidationError(
                "Kakuyomu lists the same chapter number more than once: "
                f"{', '.join(map(str, duplicated))}."
            )
        catalog = self._list_chapters.execute(ListChaptersInput(novel))
        summaries = {c.chapter: c for c in catalog.chapters}
        entries: list[EpisodeEntry] = []
        for episode, number in zip(episodes, numbers, strict=True):
            summary = summaries.get(number) if number else None
            entries.append(
                EpisodeEntry(
                    chapter=number,
                    episode=episode,
                    state=summary.state if summary else None,
                    translated=bool(
                        summary
                        and summary.runs
                        and summary.state is not ChapterState.FAILED
                    ),
                    queued=bool(
                        number and self._jobs.find_active(novel, number)
                    ),
                )
            )
        return tuple(entries)


@dataclass(frozen=True, slots=True)
class EnqueueBatchInput:
    """Select an inclusive chapter range of one novel."""

    novel: str
    first: int
    last: int
    volume: int | None = None


@dataclass(frozen=True, slots=True)
class SkippedChapter:
    """A chapter in the range that was not enqueued, and why."""

    chapter: int
    reason: str


@dataclass(frozen=True, slots=True)
class EnqueueBatchResult:
    """Jobs created and chapters skipped, in chapter order."""

    job_ids: tuple[str, ...]
    enqueued: tuple[int, ...]
    skipped: tuple[SkippedChapter, ...]


def _skip_reason(entry: EpisodeEntry | None) -> str | None:
    if entry is None:
        return "not listed on Kakuyomu"
    if entry.translated:
        return "already translated"
    if entry.queued:
        return "already queued"
    return None


class EnqueueEpisodeBatch:
    """Enqueue one episode translation job per new chapter in a range."""

    def __init__(
        self,
        registry: NovelRegistry,
        list_episodes: ListKakuyomuEpisodes,
        enqueue: EnqueueTranslation,
    ) -> None:
        self._registry = registry
        self._list_episodes = list_episodes
        self._enqueue = enqueue

    def execute(self, request: EnqueueBatchInput) -> EnqueueBatchResult:
        """Validate the range, list episodes once, then enqueue."""
        if request.first < 1 or request.last < request.first:
            raise ValidationError(
                "Chapter range must be ascending and positive."
            )
        if request.last - request.first + 1 > MAX_BATCH_CHAPTERS:
            raise ValidationError(
                f"A batch holds at most {MAX_BATCH_CHAPTERS} chapters."
            )
        novel = request.novel.strip()
        config = self._registry.novel(novel).translation
        listing = self._list_episodes.execute(ListEpisodesInput(novel))
        by_chapter = {e.chapter: e for e in listing if e.chapter}
        job_ids: list[str] = []
        enqueued: list[int] = []
        skipped: list[SkippedChapter] = []
        for chapter in range(request.first, request.last + 1):
            entry = by_chapter.get(chapter)
            reason = _skip_reason(entry)
            if reason is not None or entry is None:
                skipped.append(SkippedChapter(chapter, reason or ""))
                continue
            try:
                job = self._enqueue.execute(
                    EnqueueTranslationInput(
                        novel=novel,
                        chapter=chapter,
                        provider=config.provider,
                        model=config.model,
                        source_kind=JobSourceKind.EPISODE,
                        source_ref=entry.episode.episode_id,
                        volume=request.volume or config.default_volume,
                    )
                )
            except ValidationError as error:
                skipped.append(SkippedChapter(chapter, str(error)))
                continue
            job_ids.append(job.job_id)
            enqueued.append(chapter)
        return EnqueueBatchResult(
            tuple(job_ids), tuple(enqueued), tuple(skipped)
        )
