"""Command-line entry point for the Novel Translator workflow."""

import io
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, NoReturn

import typer
from dotenv import load_dotenv

from novel_translator.application.approve import (
    ApproveArtifact,
    ArtifactApprovalInput,
    RevokeApproval,
)
from novel_translator.application.bible_candidates import (
    DEFAULT_MIN_CHAPTERS,
    BibleCandidatesInput,
    ListBibleCandidates,
)
from novel_translator.application.bundles import (
    ExportRunBundle,
    ExportRunBundleInput,
    ImportRunBundle,
    ImportRunBundleInput,
)
from novel_translator.application.catalog import (
    ListChapters,
    ListChaptersInput,
    ListNovels,
    ResolveChapter,
    ResolveChapterInput,
)
from novel_translator.application.episode_batch import (
    EnqueueBatchInput,
    EnqueueEpisodeBatch,
    EpisodeEntry,
    ListEpisodesInput,
    ListKakuyomuEpisodes,
)
from novel_translator.application.evaluation_dataset import (
    EvaluationDatasetInput,
    ExportEvaluationDataset,
)
from novel_translator.application.export import (
    ExportArtifact,
    ExportArtifactInput,
)
from novel_translator.application.inspect import GetChapter, GetChapterInput
from novel_translator.application.jobs import EnqueueTranslation
from novel_translator.application.metrics import (
    ChapterEditMetrics,
    ChapterEditMetricsInput,
    ChapterEditMetricsResult,
)
from novel_translator.application.novels import (
    RegisterNovel,
    RegisterNovelInput,
    validate_source_filename,
)
from novel_translator.application.prepare import (
    PrepareTranslation,
    PrepareTranslationInput,
)
from novel_translator.application.previous_chapter import (
    PreviousChapterInput,
    ResolvePreviousChapter,
)
from novel_translator.application.publish import (
    PublishExport,
    PublishExportInput,
)
from novel_translator.application.published_import import (
    ImportPublishedInput,
    ImportPublishedText,
    PublishedSource,
)
from novel_translator.application.review import (
    CreateRevision,
    CreateRevisionInput,
    GetDiff,
    GetDiffInput,
    ListRevisions,
    ListRevisionsInput,
    MigrateLegacyDraft,
    MigrateLegacyDraftInput,
)
from novel_translator.application.review_checks import (
    ReviewChecks,
    ReviewChecksInput,
)
from novel_translator.application.review_evaluation import (
    EvaluateReviewChecks,
    ReviewEvaluationInput,
)
from novel_translator.application.translate import (
    StartTranslation,
    StartTranslationInput,
)
from novel_translator.domain.bible_signals import BibleSignals
from novel_translator.domain.errors import (
    NovelTranslatorError,
    ValidationError,
)
from novel_translator.domain.models import ArtifactKind, ChapterIdentity
from novel_translator.domain.review_checks import Finding
from novel_translator.infrastructure.catalog import NovelRegistry, load_catalog
from novel_translator.infrastructure.database import Database
from novel_translator.infrastructure.export import FilesystemArtifactWriter
from novel_translator.infrastructure.github import GitHubSitePublisher
from novel_translator.infrastructure.jobs import (
    SqlAlchemyTranslationJobRepository,
)
from novel_translator.infrastructure.kakuyomu import KakuyomuTableOfContents
from novel_translator.infrastructure.providers import (
    OpenCodeGoConfig,
    resolve_provider,
)
from novel_translator.infrastructure.published_sources import (
    CheckoutPublishedSource,
    GitHubPublishedSource,
)
from novel_translator.infrastructure.source import (
    load_bible,
    read_revision_input,
    read_source,
)
from novel_translator.infrastructure.working_copies import (
    SqlAlchemyWorkingCopyRepository,
)
from novel_translator.infrastructure.workspace import Workspace

app = typer.Typer(add_completion=False, no_args_is_help=True)


def load_environment() -> None:
    """Load a local .env file without replacing exported environment values."""
    load_dotenv(Path.cwd() / ".env", override=False)


def fail(error: NovelTranslatorError) -> NoReturn:
    """Render an expected error without exposing secrets."""
    typer.echo(f"Error: {error}", err=True)
    raise typer.Exit(2)


def _database(workspace: Path) -> Database:
    """Open the workspace database, migrating as needed."""
    database = Database(str(workspace / "working-copies.sqlite"))
    database.prepare()
    return database


def _working_copies(
    workspace: Path,
) -> SqlAlchemyWorkingCopyRepository:
    """Open the workspace's working copy store, migrating as needed."""
    return SqlAlchemyWorkingCopyRepository(_database(workspace))


def _list_episodes(config: Path, workspace: Path) -> ListKakuyomuEpisodes:
    """Compose the Kakuyomu episode listing over the workspace stores."""
    registry = load_catalog(config)
    database = _database(workspace)
    return ListKakuyomuEpisodes(
        registry,
        KakuyomuTableOfContents(),
        ListChapters(
            registry,
            Workspace(workspace),
            SqlAlchemyWorkingCopyRepository(database),
        ),
        SqlAlchemyTranslationJobRepository(database),
    )


def resolve_run_id(
    run_id: str | None,
    novel: str | None,
    chapter: int | None,
    run_choice: int | None,
    config: Path,
    workspace: Path,
) -> str:
    """Resolve either an explicit technical ID or a friendly chapter choice."""
    if run_id is not None:
        if novel is not None or chapter is not None or run_choice is not None:
            raise ValidationError(
                "Use either RUN_ID or --novel/--chapter, not both."
            )
        return run_id
    if novel is None or chapter is None:
        raise ValidationError("Provide RUN_ID or both --novel and --chapter.")
    resolved = ResolveChapter(
        load_catalog(config),
        Workspace(workspace),
        _working_copies(workspace),
    ).execute(ResolveChapterInput(novel, chapter, run_choice))
    if resolved.run_id is None:
        raise ValidationError("The selected chapter has no translation run.")
    return resolved.run_id


@app.command()
def novels(
    config: Path = typer.Option(
        Path("novels.yaml"), exists=True, readable=True
    ),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """List registered novels without exposing run identifiers."""
    try:
        catalog = ListNovels(
            load_catalog(config),
            Workspace(workspace),
            _working_copies(workspace),
        ).execute()
    except NovelTranslatorError as error:
        fail(error)
    for novel in catalog.novels:
        typer.echo(
            f"{novel.novel}: {novel.title} "
            f"({novel.chapter_count} chapters, {novel.run_count} runs)"
        )
    for issue in catalog.issues:
        typer.echo(
            f"Skipped run entry {issue.entry} ({issue.error.value})",
            err=True,
        )


novel_app = typer.Typer(no_args_is_help=True)
app.add_typer(novel_app, name="novel")


@novel_app.command("register")
def novel_register_command(
    novel_id: str = typer.Option(..., "--novel-id"),
    title: str = typer.Option(...),
    provider: str = typer.Option("opencode-go"),
    model: str = typer.Option(...),
    volume: int | None = typer.Option(None, min=1),
    kakuyomu_work: str | None = typer.Option(None, "--kakuyomu-work"),
    syosetu_work: str | None = typer.Option(None, "--syosetu-work"),
    bible: Path | None = typer.Option(None, exists=True, readable=True),
    bible_text: str | None = typer.Option(None, "--bible-text"),
    export_repo: str = typer.Option("gregori/novels-site", "--export-repo"),
    export_dir: str | None = typer.Option(None, "--export-dir"),
    export_template: str = typer.Option(
        "{chapter:03}.md", "--export-template"
    ),
    config: Path = typer.Option(
        Path("novels.yaml"), exists=True, readable=True
    ),
    source_dir: Path | None = typer.Option(None, "--source-dir"),
) -> None:
    """Register a novel with its bible and an empty source directory."""
    try:
        if kakuyomu_work is not None:
            stripped = kakuyomu_work.strip().rstrip("/")
            root = (
                (
                    stripped
                    if stripped.endswith("/episodes")
                    else f"{stripped}/episodes"
                )
                if stripped
                else None
            )
        else:
            root = None
        sources: dict[str, str] | None = None
        if source_dir is not None:
            if not source_dir.is_dir():
                raise ValidationError(
                    "Source directory for initial chapters is not "
                    f"a directory: {source_dir}."
                )
            collected: dict[str, str] = {}
            for entry in sorted(source_dir.iterdir(), key=lambda p: p.name):
                if entry.is_file() and not entry.is_symlink():
                    validate_source_filename(entry.name)
                    collected[entry.name] = entry.read_text(encoding="utf-8")
            sources = collected or None
        result = RegisterNovel(load_catalog(config)).execute(
            RegisterNovelInput(
                novel_id=novel_id,
                title=title,
                model=model,
                export_repository=export_repo,
                bible_text=bible_text,
                bible_path=bible,
                source_files=sources,
                kakuyomu_episode_root=root,
                syosetu_episode_root=(syosetu_work or "").strip() or None,
                provider=provider,
                default_volume=volume,
                export_directory=export_dir,
                export_filename_template=export_template,
            )
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(
        f"Registered: {result.novel_id} "
        f"({result.source_directory} sources, bible {result.bible})"
    )


@app.command()
def chapters(
    novel: str,
    config: Path = typer.Option(
        Path("novels.yaml"), exists=True, readable=True
    ),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """List chapter states and ordinal choices without full run IDs."""
    try:
        catalog = ListChapters(
            load_catalog(config),
            Workspace(workspace),
            _working_copies(workspace),
        ).execute(ListChaptersInput(novel))
    except NovelTranslatorError as error:
        fail(error)
    for chapter in catalog.chapters:
        typer.echo(
            f"{chapter.chapter}: {chapter.state.value} "
            f"({len(chapter.runs)} runs)"
        )
        if chapter.run_selection_required:
            for run in chapter.runs:
                typer.echo(
                    f"  choice {run.choice}: {run.timestamp} "
                    f"{run.model} [{run.status}]"
                )
        if chapter.source_selection_required:
            for source in chapter.sources:
                typer.echo(f"  source {source.choice}: {source.filename}")
    for issue in catalog.issues:
        typer.echo(
            f"Skipped run entry {issue.entry} ({issue.error.value})",
            err=True,
        )


@app.command()
def translate(
    novel: str = typer.Option(...),
    chapter: int = typer.Option(..., min=1),
    source: str | None = typer.Option(None),
    episode: str | None = typer.Option(None),
    bible: Path | None = typer.Option(None, exists=True, readable=True),
    config: Path = typer.Option(Path("novels.yaml")),
    source_choice: int | None = typer.Option(None, min=1),
    workspace: Path = typer.Option(Path(".novel-translator")),
    base_url: str = typer.Option(..., envvar="NOVEL_TRANSLATOR_BASE_URL"),
    model: str | None = typer.Option(None, envvar="NOVEL_TRANSLATOR_MODEL"),
    api_key: str = typer.Option(
        ..., envvar="NOVEL_TRANSLATOR_API_KEY", hide_input=True
    ),
    provider: str | None = typer.Option(None),
    volume: int | None = typer.Option(None, min=1),
    request_timeout: float = typer.Option(90.0, min=1.0),
    segment_limit: int = typer.Option(60_000, min=1),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Translate a registered chapter into an immutable draft."""
    try:
        registry = load_catalog(config)
        prepared = PrepareTranslation(registry).execute(
            PrepareTranslationInput(
                novel=novel,
                chapter=chapter,
                source=source,
                episode=episode,
                source_choice=source_choice,
                bible=bible,
                provider=provider,
                model=model,
                volume=volume,
            )
        )
        selection = resolve_provider(
            prepared.provider,
            OpenCodeGoConfig(
                base_url, prepared.model, api_key, request_timeout
            ),
        )
        store = Workspace(workspace)
        previous = ResolvePreviousChapter(store).execute(
            PreviousChapterInput(
                registry.run_identities(prepared.novel), prepared.chapter
            )
        )
        result = StartTranslation(store, selection.gateway).execute(
            StartTranslationInput(
                identity=ChapterIdentity(prepared.novel, prepared.chapter),
                source=read_source(prepared.source),
                bible=load_bible(prepared.bible),
                provider=selection.name,
                model=selection.model,
                previous_chapter=previous,
                volume=prepared.volume,
                progress=lambda index, total, attempt: typer.echo(
                    f"Translating segment {index}/{total} "
                    f"(attempt {attempt}/3)...",
                    err=True,
                ),
                retry_notice=lambda index, total, attempt, error: typer.echo(
                    f"Request failed for segment {index}/{total} "
                    f"(attempt {attempt}/3): {type(error).__name__}",
                    err=True,
                ),
                segment_limit=segment_limit,
            )
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(
        json.dumps({"run_id": result.run_id})
        if json_output
        else f"Draft created: {prepared.novel} chapter {prepared.chapter}"
    )


@app.command()
def approve(
    run_id: str | None = typer.Argument(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    revoke: bool = False,
    revision: str | None = typer.Option(None),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Append an approval or revocation event for one verified artifact."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        use_case = (
            RevokeApproval(Workspace(workspace))
            if revoke
            else ApproveArtifact(Workspace(workspace))
        )
        event = use_case.execute(
            ArtifactApprovalInput(selected_run_id, revision)
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(
        json.dumps(asdict(event))
        if json_output
        else f"Approval recorded: {event.approved}"
    )


@app.command("export")
def export_command(
    run_id: str | None = typer.Argument(None),
    destination: Path | None = typer.Option(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    title: str | None = typer.Option(None),
    publish_date: str | None = typer.Option(None, "--publish-date"),
    workspace: Path = typer.Option(Path(".novel-translator")),
    overwrite: bool = typer.Option(False, "--overwrite"),
    site_root: Path | None = typer.Option(
        None, "--site-root", envvar="NOVEL_TRANSLATOR_SITE_ROOT"
    ),
    revision: str | None = typer.Option(None),
) -> None:
    """Export an approved draft without building, pushing or publishing."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        if destination is None:
            if novel is None or chapter is None:
                raise ValidationError(
                    "Provide --destination with a technical RUN_ID."
                )
            destination = load_catalog(config).export_destination(
                novel, chapter, site_root
            )
        result = ExportArtifact(
            Workspace(workspace), FilesystemArtifactWriter()
        ).execute(
            ExportArtifactInput(
                run_id=selected_run_id,
                destination=destination,
                revision_id=revision,
                title=title,
                overwrite=overwrite,
                publish_date=publish_date,
            )
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(f"Exported: {result.path}")


@app.command("publish")
def publish_command(
    run_id: str | None = typer.Argument(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    revision: str | None = typer.Option(None),
    title: str | None = typer.Option(None),
    publish_date: str | None = typer.Option(None, "--publish-date"),
    github_token: str | None = typer.Option(
        None, "--github-token", envvar="NOVEL_TRANSLATOR_GITHUB_TOKEN"
    ),
) -> None:
    """Open a novels-site pull request for one approved artifact."""
    try:
        if novel is None or chapter is None:
            raise ValidationError("Provide both --novel and --chapter.")
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        if github_token is None:
            raise ValidationError(
                "Provide --github-token or NOVEL_TRANSLATOR_GITHUB_TOKEN."
            )
        registry = load_catalog(config)
        result = PublishExport(
            Workspace(workspace),
            registry,
            GitHubSitePublisher(github_token),
        ).execute(
            PublishExportInput(
                run_id=selected_run_id,
                novel=novel,
                chapter=chapter,
                revision_id=revision,
                title=title,
                publish_date=publish_date,
            )
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(f"Published: {result.pull_request_url or result.git_commit}")


@app.command()
def inspect(
    run_id: str | None = typer.Argument(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    include_draft: bool = False,
    revision: str | None = typer.Option(None),
    include_content: bool = typer.Option(False),
) -> None:
    """Inspect run metadata or one immutable revision; content is opt-in."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        data = (
            GetChapter(Workspace(workspace))
            .execute(
                GetChapterInput(
                    run_id=selected_run_id,
                    include_draft=include_draft,
                    revision_id=revision,
                    include_content=include_content,
                )
            )
            .data
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@app.command()
def revise(
    run_id: str | None = typer.Argument(None),
    input: Path = typer.Option(..., exists=True, readable=True),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    parent: str | None = typer.Option(None),
    note: str | None = typer.Option(None),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Create an immutable human revision from a verified parent artifact."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        record = CreateRevision(Workspace(workspace)).execute(
            CreateRevisionInput(
                selected_run_id, read_revision_input(input), parent, note
            )
        )
    except NovelTranslatorError as error:
        fail(error)
    payload = {
        "revision_id": record.revision_id,
        "content_hash": record.content_hash,
        "parent": asdict(record.parent),
    }
    typer.echo(
        json.dumps(payload)
        if json_output
        else f"Revision created: {record.revision_id}"
    )


@app.command()
def revisions(
    run_id: str | None = typer.Argument(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """List immutable revisions without exposing their content."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        summaries = ListRevisions(Workspace(workspace)).execute(
            ListRevisionsInput(selected_run_id)
        )
        payload: list[dict[str, object]] = []
        for summary in summaries:
            item = asdict(summary.record)
            item["approved"] = summary.approved
            payload.append(item)
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@app.command("diff")
def diff_command(
    run_id: str | None = typer.Argument(None),
    revision: str = typer.Option(...),
    against: str | None = typer.Option(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """Render a unified diff for one revision and its selected parent."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        result = GetDiff(Workspace(workspace)).execute(
            GetDiffInput(selected_run_id, revision, against)
        )
        typer.echo(result.content, nl=False)
    except NovelTranslatorError as error:
        fail(error)


metrics_app = typer.Typer(no_args_is_help=True)
app.add_typer(metrics_app, name="metrics")


def _format_duration(seconds: float) -> str:
    """Render a non-negative duration as days, hours and minutes."""
    minutes = int(max(seconds, 0) // 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    return f"{days}d {hours}h {minutes}m"


def _render_metrics(result: ChapterEditMetricsResult) -> str:
    """Render chapter edit metrics for everyday reading."""
    counts = result.counts
    approved = (
        f"revision ({result.revision_count} in chain)"
        if result.approved_kind is ArtifactKind.REVISION
        else "generated draft"
    )
    return "\n".join(
        [
            f"Novel: {result.identity.novel}  "
            f"Chapter: {result.identity.chapter}",
            f"Model: {result.provider}/{result.model}  "
            f"Prompt: {result.prompt_version}  "
            f"Bible: {result.bible_version or '-'}",
            f"Approved: {approved}",
            f"Lines: +{counts.lines_added} -{counts.lines_removed} "
            f"~{counts.lines_changed}",
            f"Words changed: {counts.words_changed}/{counts.draft_words} "
            f"({counts.edit_rate:.1%})",
            "Time to approval: "
            f"{_format_duration(result.seconds_to_approval)}",
            *_render_signals(result.signals),
        ]
    )


def _metrics_payload(result: ChapterEditMetricsResult) -> dict[str, Any]:
    """Serialize metrics, including the derived edit rate."""
    payload = asdict(result)
    payload["counts"]["edit_rate"] = result.counts.edit_rate
    return payload


def _render_signals(signals: BibleSignals) -> list[str]:
    """Render bible signals, listing only what changed."""
    terms = signals.terms
    lines = [
        f"Terms in source: {len(terms)}  "
        f"draft adherent: {sum(t.in_draft for t in terms)}  "
        f"approved adherent: {sum(t.in_approved for t in terms)}"
    ]
    lines += [
        f"  missed term: {t.source_term} -> {t.expected}"
        f" (approved: {'yes' if t.in_approved else 'no'})"
        for t in terms
        if not t.in_draft
    ]
    changed = [
        count
        for count in (*signals.names, *signals.honorifics)
        if count.draft != count.approved
    ]
    lines += [f"  {c.form}: {c.draft} -> {c.approved}" for c in changed]
    lines += [
        f"  substitution: {s.draft} -> {s.approved} (x{s.count})"
        for s in signals.substitutions[:10]
    ]
    return lines


review_app = typer.Typer(no_args_is_help=True)
app.add_typer(review_app, name="review")


def _render_finding(finding: Finding) -> str:
    """Render one finding as a single readable line."""
    where = f"line {finding.line}: " if finding.line is not None else ""
    quote = f'"{finding.quote}" ' if finding.quote is not None else ""
    if finding.suggestion is None:
        hint = ""
    elif finding.suggestion:
        hint = f"-> {finding.suggestion} "
    else:
        hint = "-> remove "
    return f"[{finding.rule}] {where}{quote}{hint}({finding.message})"


@review_app.command("checks")
def review_checks_command(
    run_id: str | None = typer.Argument(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """List deterministic review findings for a generated draft."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        result = ReviewChecks(
            load_catalog(config), Workspace(workspace)
        ).execute(ReviewChecksInput(selected_run_id))
    except NovelTranslatorError as error:
        fail(error)
    if json_output:
        typer.echo(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return
    typer.echo(
        f"{result.identity.novel} chapter {result.identity.chapter} · "
        f"checks v{result.checks_version} · "
        f"{len(result.findings)} findings"
    )
    for finding in result.findings:
        typer.echo(_render_finding(finding))


def _ratio(value: float | None) -> str:
    """Render an optional ratio as a percentage."""
    return "—" if value is None else f"{value:.0%}"


@review_app.command("evaluate")
def review_evaluate_command(
    novel: str = typer.Argument(...),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    json_output: bool = typer.Option(False, "--json"),
    uncovered: bool = typer.Option(
        False, "--uncovered", help="List the edits no finding pointed at."
    ),
) -> None:
    """Measure each check against the edits in approved chapters."""
    try:
        result = EvaluateReviewChecks(
            load_catalog(config), Workspace(workspace)
        ).execute(ReviewEvaluationInput(novel))
    except NovelTranslatorError as error:
        fail(error)
    if json_output:
        payload = asdict(result)
        payload["coverage"] = result.coverage
        for rule, item in zip(payload["rules"], result.rules, strict=True):
            rule["precision"] = item.precision
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    typer.echo(
        f"checks v{result.checks_version} · {result.runs} approved runs · "
        f"{result.edits} edits · coverage {_ratio(result.coverage)}"
    )
    for rule in result.rules:
        dismissed = f", {rule.dismissed} dismissed" if rule.dismissed else ""
        typer.echo(
            f"{rule.rule}: {rule.confirmed}/{rule.findings} confirmed "
            f"(precision {_ratio(rule.precision)}), "
            f"{rule.covered_edits} edits covered{dismissed}"
        )
    if not result.rules:
        typer.echo("No findings on approved chapters.")
    if uncovered:
        typer.echo(f"Uncovered edits: {len(result.uncovered)}")
        for edit in result.uncovered:
            typer.echo(
                f"chapter {edit.chapter}: «{edit.before}» → «{edit.after}»"
            )
    for issue in result.issues:
        typer.echo(f"Issue: run {issue.run_id[:8]}: {issue.reason}", err=True)


@metrics_app.command("chapter")
def metrics_chapter_command(
    run_id: str | None = typer.Argument(None),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Show edits from the generated draft to the approved artifact."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        result = ChapterEditMetrics(Workspace(workspace)).execute(
            ChapterEditMetricsInput(selected_run_id)
        )
    except NovelTranslatorError as error:
        fail(error)
    if json_output:
        typer.echo(
            json.dumps(_metrics_payload(result), ensure_ascii=False, indent=2)
        )
    else:
        typer.echo(_render_metrics(result))


@metrics_app.command("candidates")
def metrics_candidates_command(
    novel: str = typer.Argument(...),
    min_chapters: int = typer.Option(DEFAULT_MIN_CHAPTERS, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """List reviewer substitutions recurring across approved chapters."""
    try:
        result = ListBibleCandidates(
            load_catalog(config), Workspace(workspace)
        ).execute(BibleCandidatesInput(novel, min_chapters))
    except NovelTranslatorError as error:
        fail(error)
    if json_output:
        typer.echo(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return
    typer.echo(f"Approved runs measured: {result.measured_runs}")
    for candidate in result.candidates:
        chapters = ", ".join(str(c) for c in candidate.chapters)
        typer.echo(
            f"{candidate.draft} -> {candidate.approved} (chapters {chapters})"
        )
    if not result.candidates:
        typer.echo("No recurring substitutions.")
    for issue in result.issues:
        typer.echo(f"Issue: run {issue.run_id[:8]}: {issue.reason}", err=True)


@metrics_app.command("export")
def metrics_export_command(
    novel: str = typer.Argument(...),
    output: Path = typer.Option(..., dir_okay=False),
    overwrite: bool = typer.Option(False),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """Write one JSONL evaluation record per approved, measurable run."""
    if output.exists() and not overwrite:
        fail(ValidationError(f"{output} exists; pass --overwrite."))
    try:
        result = ExportEvaluationDataset(
            load_catalog(config), Workspace(workspace)
        ).execute(EvaluationDatasetInput(novel))
    except NovelTranslatorError as error:
        fail(error)
    lines = [
        json.dumps(
            {**asdict(record), "metrics": _metrics_payload(record.metrics)},
            ensure_ascii=False,
            sort_keys=True,
        )
        for record in result.records
    ]
    partial = output.with_name(output.name + ".partial")
    with partial.open("w", encoding="utf-8", newline="\n") as handle:
        handle.writelines(line + "\n" for line in lines)
    partial.replace(output)
    typer.echo(f"Records written: {len(lines)} -> {output}")
    for issue in result.issues:
        typer.echo(f"Issue: run {issue.run_id[:8]}: {issue.reason}", err=True)


site_app = typer.Typer(no_args_is_help=True)
app.add_typer(site_app, name="site")


def _published_source(
    registry: NovelRegistry, site_root: Path | None, github_token: str | None
) -> PublishedSource:
    """Prefer the local checkout; fall back to the default branch on GitHub."""
    if site_root is not None:
        return CheckoutPublishedSource(registry, site_root)
    if github_token:
        return GitHubPublishedSource(
            registry, GitHubSitePublisher(github_token)
        )
    fail(
        ValidationError(
            "Provide the novels-site checkout (--site-root) "
            "or NOVEL_TRANSLATOR_GITHUB_TOKEN."
        )
    )


@site_app.command("import")
def site_import_command(
    novel: str = typer.Argument(...),
    chapter: int | None = typer.Option(None, min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
    site_root: Path | None = typer.Option(
        None, "--site-root", envvar="NOVEL_TRANSLATOR_SITE_ROOT"
    ),
    github_token: str | None = typer.Option(
        None, "--github-token", envvar="NOVEL_TRANSLATOR_GITHUB_TOKEN"
    ),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """Import published chapters that differ from their approved artifact.

    Reads the local checkout when --site-root is given, else the default
    branch on GitHub.
    """
    try:
        registry = load_catalog(config)
        source = _published_source(registry, site_root, github_token)
        result = ImportPublishedText(
            registry, Workspace(workspace), source
        ).execute(ImportPublishedInput(novel, chapter, dry_run))
    except NovelTranslatorError as error:
        fail(error)
    for item in result.chapters:
        typer.echo(
            f"chapter {item.chapter} ({item.run_id[:8]}): {item.outcome}"
        )
    if not result.chapters:
        typer.echo("No approved chapters to compare.")
    for issue in result.issues:
        where = f"chapter {issue.chapter}" if issue.chapter else "run"
        typer.echo(f"Issue: {where}: {issue.reason}", err=True)


kakuyomu_app = typer.Typer(no_args_is_help=True)
app.add_typer(kakuyomu_app, name="kakuyomu")


def _episode_status(entry: EpisodeEntry) -> str:
    """Describe an episode's local state in one word or phrase."""
    if entry.chapter is None:
        return "special (not batchable)"
    if entry.queued:
        return "queued"
    if entry.state is None:
        return "new"
    return entry.state.value.replace("_", " ")


@kakuyomu_app.command("episodes")
def kakuyomu_episodes_command(
    novel: str = typer.Argument(...),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """List the novel's Kakuyomu episodes with their local state."""
    try:
        entries = _list_episodes(config, workspace).execute(
            ListEpisodesInput(novel)
        )
    except NovelTranslatorError as error:
        fail(error)
    for entry in entries:
        number = str(entry.chapter) if entry.chapter else "-"
        typer.echo(
            f"{number:>4}  {entry.episode.published_at[:10]}  "
            f"{_episode_status(entry):<24}  {entry.episode.title}"
        )


@app.command("translate-batch")
def translate_batch_command(
    novel: str = typer.Option(...),
    first: int = typer.Option(..., "--from", min=1),
    last: int = typer.Option(..., "--to", min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
) -> None:
    """Queue Kakuyomu episode translations for a chapter range."""
    try:
        registry = load_catalog(config)
        database = _database(workspace)
        jobs = SqlAlchemyTranslationJobRepository(database)
        result = EnqueueEpisodeBatch(
            registry,
            _list_episodes(config, workspace),
            EnqueueTranslation(jobs),
        ).execute(EnqueueBatchInput(novel, first, last))
    except NovelTranslatorError as error:
        fail(error)
    for chapter in result.enqueued:
        typer.echo(f"Queued chapter {chapter}")
    for item in result.skipped:
        typer.echo(f"Skipped chapter {item.chapter}: {item.reason}")
    if result.enqueued:
        typer.echo("Run novel-translator-worker to process the queue.")


bundle_app = typer.Typer(no_args_is_help=True)
app.add_typer(bundle_app, name="bundle")


@bundle_app.command("export")
def bundle_export_command(
    run_id: str | None = typer.Argument(None),
    output: Path | None = typer.Option(None, "-o", "--output"),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Bundle one verified run for local and web sync."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        result = ExportRunBundle(Workspace(workspace)).execute(
            ExportRunBundleInput(selected_run_id)
        )
        destination = output or Path(result.filename)
        destination.write_bytes(result.payload)
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(
        json.dumps({"run_id": result.run_id, "path": str(destination)})
        if json_output
        else f"Bundle exported: {destination}"
    )


@bundle_app.command("import")
def bundle_import_command(
    bundle: Path = typer.Argument(..., exists=True, readable=True),
    workspace: Path = typer.Option(Path(".novel-translator")),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Verify and store one run bundle without touching session state."""
    try:
        result = ImportRunBundle(Workspace(workspace)).execute(
            ImportRunBundleInput(bundle.read_bytes())
        )
    except NovelTranslatorError as error:
        fail(error)
    typer.echo(
        json.dumps(
            {
                "run_id": result.run_id,
                "novel": result.novel,
                "chapter": result.chapter,
                "created": result.created,
            }
        )
        if json_output
        else (
            f"Bundle imported: {result.novel} chapter {result.chapter}"
            + ("" if result.created else " (already present)")
        )
    )


@app.command("migrate-legacy-draft")
def migrate_legacy_draft_command(
    run_id: str | None = typer.Argument(None),
    as_published: bool = typer.Option(False, "--as-published"),
    novel: str | None = typer.Option(None),
    chapter: int | None = typer.Option(None, min=1),
    run_choice: int | None = typer.Option(None, min=1),
    config: Path = typer.Option(Path("novels.yaml")),
    workspace: Path = typer.Option(Path(".novel-translator")),
    note: str | None = typer.Option(None),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Snapshot a legacy published draft without claiming generated output."""
    try:
        selected_run_id = resolve_run_id(
            run_id, novel, chapter, run_choice, config, workspace
        )
        record = MigrateLegacyDraft(Workspace(workspace)).execute(
            MigrateLegacyDraftInput(selected_run_id, as_published, note)
        )
    except NovelTranslatorError as error:
        fail(error)
    payload = {
        "revision_id": record.revision_id,
        "content_hash": record.content_hash,
        "parent": asdict(record.parent),
    }
    typer.echo(
        json.dumps(payload)
        if json_output
        else f"Legacy revision created: {record.revision_id}"
    )


def main() -> None:
    """Run the CLI application with UTF-8 output, even when redirected."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    load_environment()
    app()
