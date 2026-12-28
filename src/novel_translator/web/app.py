"""FastAPI application factory and entry point for the web room."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from novel_translator.application.approve import (
    ApproveArtifact,
    RevokeApproval,
)
from novel_translator.application.bundles import (
    ExportRunBundle,
    ImportRunBundle,
)
from novel_translator.application.catalog import (
    ListChapters,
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
from novel_translator.domain.errors import (
    ApprovalRequired,
    CollisionRequired,
    IntegrityError,
    NovelTranslatorError,
    PublicationError,
)
from novel_translator.infrastructure.catalog import (
    NovelRegistry,
    ensure_catalog_seeded,
    load_catalog,
)
from novel_translator.infrastructure.database import Database
from novel_translator.infrastructure.discovery import FilesystemDiscovery
from novel_translator.infrastructure.export import FilesystemArtifactWriter
from novel_translator.infrastructure.github import GitHubSitePublisher
from novel_translator.infrastructure.jobs import (
    SqlAlchemyTranslationJobRepository,
)
from novel_translator.infrastructure.kakuyomu import KakuyomuTableOfContents
from novel_translator.infrastructure.published_sources import (
    CheckoutPublishedSource,
    GitHubPublishedSource,
)
from novel_translator.infrastructure.working_copies import (
    SqlAlchemyWorkingCopyRepository,
)
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.web import routes
from novel_translator.web.auth import AuthMiddleware, build_auth_state
from novel_translator.web.routes.auth import router as auth_router
from novel_translator.web.routes.translate import router as translate_router
from novel_translator.web.services import Services
from novel_translator.web.viewmodels import (
    diff_html,
    format_duration,
    format_elapsed,
    format_percent,
    format_timestamp,
    render_markdown,
    state_class,
    state_label,
)

_PACKAGE = Path(__file__).parent
TEMPLATES = _PACKAGE / "templates"
STATIC = _PACKAGE / "static"


def _status_for(error: NovelTranslatorError) -> int:
    """Map one typed application error onto an HTTP status."""
    if isinstance(error, PublicationError):
        return 502
    if isinstance(
        error, (IntegrityError, ApprovalRequired, CollisionRequired)
    ):
        return 409
    return 400


def _publish_export(
    registry: NovelRegistry,
    workspace: Workspace,
    github_token: str | None,
) -> PublishExport | None:
    """Build the publication use case only when a token is configured."""
    if github_token is None:
        return None
    publisher = GitHubSitePublisher(github_token)
    return PublishExport(workspace, registry, publisher)


def _import_published(
    registry: NovelRegistry,
    workspace: Workspace,
    site_root: Path | None,
    github_token: str | None,
) -> ImportPublishedText | None:
    """Compare with the checkout when present, else with GitHub, else off."""
    if site_root is not None:
        source = CheckoutPublishedSource(registry, site_root)
    elif github_token is not None:
        source = GitHubPublishedSource(
            registry, GitHubSitePublisher(github_token)
        )
    else:
        return None
    return ImportPublishedText(registry, workspace, source)


def asset_version() -> str:
    """Return a short hash of the app assets for cache busting."""
    digest = hashlib.sha256()
    for name in ("app.css", "app.js"):
        digest.update((STATIC / name).read_bytes())
    return digest.hexdigest()[:12]


def _register_filters(templates: Jinja2Templates) -> None:
    """Expose presentation helpers to templates as Jinja filters."""
    templates.env.filters["state_label"] = state_label
    templates.env.filters["state_class"] = state_class
    templates.env.filters["timestamp"] = format_timestamp
    templates.env.filters["elapsed"] = format_elapsed
    templates.env.filters["markdown"] = render_markdown
    templates.env.filters["diff"] = diff_html
    templates.env.filters["percent"] = format_percent
    templates.env.filters["duration"] = format_duration


_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _OriginCheckMiddleware(BaseHTTPMiddleware):
    """Refuse cross-site mutating requests with 403."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method in _MUTATING_METHODS:
            # Absent Origin/Referer is allowed on purpose: modern browsers
            # always send Origin on cross-site POSTs, while non-browser
            # clients send neither. The signed session cookie remains
            # the barrier for those; see deploy/README.md.
            if request.headers.get("sec-fetch-site") == "cross-site":
                return PlainTextResponse(
                    "Cross-site request refused.", status_code=403
                )
            presented = request.headers.get("origin") or request.headers.get(
                "referer"
            )
            if presented is not None:
                expected = request.url.hostname or ""
                actual = urlsplit(presented).hostname or ""
                if actual != expected:
                    return PlainTextResponse(
                        "Cross-site request refused.", status_code=403
                    )
        return await call_next(request)


class _CatalogReloadMiddleware(BaseHTTPMiddleware):
    """Refresh the mutable catalog projection before every web request."""

    _max_stale_serves: int = 3

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path == "/healthz" or request.url.path.startswith(
            "/static/"
        ):
            return await call_next(request)
        services: Services = request.app.state.services
        try:
            # Serve the last good projection while the catalog on disk
            # is momentarily unreadable; persistent corruption answers
            # 500 after a few stale serves so operators notice.
            services.registry.reload()
        except NovelTranslatorError:
            failures = int(
                getattr(request.app.state, "catalog_reload_failures", 0)
            )
            request.app.state.catalog_reload_failures = failures + 1
            if failures + 1 > self._max_stale_serves:
                return PlainTextResponse(
                    "Novel catalog is unavailable.", status_code=500
                )
            return await call_next(request)
        request.app.state.catalog_reload_failures = 0
        return await call_next(request)


def create_app(
    catalog_path: str | Path,
    workspace_root: str | Path,
    database_url: str,
    site_root: str | Path | None = None,
    github_token: str | None = None,
    catalog_seed: str | Path | None = None,
) -> FastAPI:
    """Compose the reading and review room over shared use cases."""
    catalog_target = Path(catalog_path)
    if catalog_seed is not None:
        ensure_catalog_seeded(Path(catalog_seed), catalog_target)
    registry = load_catalog(catalog_target)
    workspace = Workspace(Path(workspace_root))
    database = Database(database_url)
    database.prepare()
    working_copies = SqlAlchemyWorkingCopyRepository(database)
    job_store = SqlAlchemyTranslationJobRepository(database)
    auth = build_auth_state(
        os.environ.get("NOVEL_TRANSLATOR_AUTH_PASSWORD_HASH"),
        os.environ.get("NOVEL_TRANSLATOR_SESSION_SECRET"),
    )
    list_chapters = ListChapters(registry, workspace, working_copies)
    enqueue_translation = EnqueueTranslation(job_store)
    list_episodes = ListKakuyomuEpisodes(
        registry, KakuyomuTableOfContents(), list_chapters, job_store
    )
    checkout = Path(site_root).resolve() if site_root is not None else None
    services = Services(
        registry=registry,
        discovery=Discovery(FilesystemDiscovery(workspace.storage)),
        list_dashboard=ListDashboard(registry, workspace, working_copies),
        list_chapters=list_chapters,
        resolve_chapter=ResolveChapter(registry, workspace, working_copies),
        read_chapter_for_review=ReadChapterForReview(
            registry, workspace, working_copies
        ),
        list_revisions=ListRevisions(workspace),
        novel_metrics=NovelMetrics(registry, workspace),
        evaluate_review=EvaluateReviewChecks(registry, workspace),
        get_diff=GetDiff(workspace),
        approve_artifact=ApproveArtifact(workspace),
        revoke_approval=RevokeApproval(workspace),
        correct_volume=CorrectVolume(workspace),
        export_artifact=ExportArtifact(workspace, FilesystemArtifactWriter()),
        preview_export=PreviewExport(workspace),
        list_export_history=ListExportHistory(workspace),
        publish_export=_publish_export(registry, workspace, github_token),
        register_site_title=(
            RegisterSiteTitle(registry, GitHubSitePublisher(github_token))
            if github_token
            else None
        ),
        export_run_bundle=ExportRunBundle(workspace),
        import_run_bundle=ImportRunBundle(workspace, registry),
        register_novel=RegisterNovel(registry),
        read_novel_settings=ReadNovelSettings(registry),
        update_novel_settings=UpdateNovelSettings(registry),
        get_working_copy=GetWorkingCopy(working_copies),
        read_review_version=ReadReviewVersion(workspace, working_copies),
        start_working_copy=StartWorkingCopy(workspace, working_copies),
        save_working_copy=SaveWorkingCopy(working_copies),
        discard_working_copy=DiscardWorkingCopy(working_copies),
        get_working_copy_diff=GetWorkingCopyDiff(workspace, working_copies),
        create_revision_from_working_copy=CreateRevisionFromWorkingCopy(
            workspace, working_copies
        ),
        enqueue_translation=enqueue_translation,
        get_translation_job=GetTranslationJob(job_store),
        list_translation_jobs=ListTranslationJobs(job_store),
        cancel_translation_job=RequestJobCancellation(job_store),
        retry_translation_job=RetryTranslationJob(job_store),
        list_episodes=list_episodes,
        enqueue_episode_batch=EnqueueEpisodeBatch(
            registry, list_episodes, enqueue_translation
        ),
        review_checks=ReviewChecks(registry, workspace),
        dismiss_finding=DismissFinding(workspace),
        import_published=_import_published(
            registry, workspace, checkout, github_token
        ),
        site_root=checkout,
    )
    app = FastAPI(
        title="Novel Translator",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.auth = auth
    app.state.services = services
    assets = {"asset_version": asset_version()}
    templates = Jinja2Templates(
        directory=str(TEMPLATES), context_processors=[lambda _: assets]
    )
    _register_filters(templates)
    app.state.templates = templates
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
    app.include_router(auth_router)
    app.include_router(translate_router)
    app.include_router(routes.router)
    app.add_middleware(AuthMiddleware)
    app.add_middleware(_OriginCheckMiddleware)
    app.add_middleware(_CatalogReloadMiddleware)

    async def _healthz() -> PlainTextResponse:
        """Answer orchestrator probes without templates or state."""
        return PlainTextResponse("ok")

    app.add_api_route("/healthz", _healthz, include_in_schema=False)

    async def _application_error(
        request: Request, error: NovelTranslatorError
    ) -> HTMLResponse:
        """Render expected application failures as orienting pages."""
        message = str(error) or "The requested action is not available."
        if routes.wants_partial(request):
            return templates.TemplateResponse(
                request,
                "partials/notice.html",
                {"message": message, "kind": "warn"},
                status_code=_status_for(error),
            )
        return templates.TemplateResponse(
            request,
            "error.html",
            {"message": message, "status": _status_for(error)},
            status_code=_status_for(error),
        )

    async def _http_error(
        request: Request, error: StarletteHTTPException
    ) -> HTMLResponse:
        """Render missing pages in the same editorial voice."""
        detail = error.detail
        message = (
            detail if detail != "Not Found" else "This page does not exist."
        )
        return templates.TemplateResponse(
            request,
            "error.html",
            {"message": message, "status": error.status_code},
            status_code=error.status_code,
        )

    app.exception_handler(NovelTranslatorError)(_application_error)
    app.exception_handler(StarletteHTTPException)(_http_error)

    return app


def main() -> None:
    """Run the web room from environment configuration."""
    load_dotenv(Path.cwd() / ".env", override=False)
    workspace = Path(
        os.environ.get("NOVEL_TRANSLATOR_WORKSPACE", ".novel-translator")
    )
    database_url = os.environ.get(
        "NOVEL_TRANSLATOR_DATABASE",
        f"sqlite:///{(workspace / 'working-copies.sqlite').as_posix()}",
    )
    site_root = os.environ.get("NOVEL_TRANSLATOR_SITE_ROOT")
    github_token = os.environ.get("NOVEL_TRANSLATOR_GITHUB_TOKEN")
    app = create_app(
        catalog_path=os.environ.get(
            "NOVEL_TRANSLATOR_CATALOG", "/data/novels.yaml"
        ),
        workspace_root=workspace,
        database_url=database_url,
        site_root=site_root,
        github_token=github_token,
        catalog_seed=os.environ.get(
            "NOVEL_TRANSLATOR_CATALOG_SEED", "/app/novels.yaml"
        ),
    )
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("NOVEL_TRANSLATOR_WEB_HOST", "127.0.0.1"),
        port=int(os.environ.get("NOVEL_TRANSLATOR_WEB_PORT", "8000")),
        # Traefik terminates TLS in front of this pod, so the client IP
        # and scheme come from its proxy headers. The pod is reachable
        # only through the ClusterIP service, never directly.
        forwarded_allow_ips="*",
    )
