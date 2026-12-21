"""Compare a chapter with the published novels-site text and import it."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from novel_translator.application.published_import import (
    ImportPublishedInput,
    ImportPublishedResult,
)
from novel_translator.application.working_copy import GetWorkingCopyInput
from novel_translator.domain.errors import NovelTranslatorError
from novel_translator.infrastructure.site_checkout import site_commit
from novel_translator.web.routes.support import (
    chapter_urls,
    parse_choice,
    redirect_done,
    require_novel,
)
from novel_translator.web.services import Services
from novel_translator.web.viewmodels import diff_html

router = APIRouter()


def _site_root(services: Services) -> Path:
    if services.site_root is None:
        raise NovelTranslatorError(
            "No site checkout is configured on this host, "
            "so the published text cannot be compared."
        )
    return services.site_root


def _compare(
    services: Services, novel: str, chapter: int, *, dry_run: bool
) -> ImportPublishedResult:
    root = _site_root(services)
    return services.import_published.execute(
        ImportPublishedInput(
            novel,
            root,
            chapter,
            dry_run,
            None if dry_run else site_commit(root),
        )
    )


def _chapter_issues(result: ImportPublishedResult, chapter: int) -> list[str]:
    """Keep this chapter's issues; run-level ones concern other runs too."""
    return [i.reason for i in result.issues if i.chapter == chapter]


def _stale_copy(services: Services, result: ImportPublishedResult) -> bool:
    """Report an active working copy not based on the approved artifact."""
    if not result.chapters:
        return False
    found = result.chapters[0]
    copy = services.get_working_copy.execute(GetWorkingCopyInput(found.run_id))
    return copy is not None and copy.base_content_hash != found.approved_hash


@router.get(
    "/novels/{novel}/chapters/{chapter}/published",
    response_class=HTMLResponse,
    name="published",
)
def published_panel(
    request: Request, novel: str, chapter: int, run_choice: int | None = None
) -> HTMLResponse:
    """Render how the published text compares with the approved artifact."""
    services: Services = request.app.state.services
    templates = request.app.state.templates
    require_novel(services, novel)
    context: dict[str, object] = {
        "urls": chapter_urls(novel, chapter, run_choice),
        "run_choice": run_choice,
    }
    try:
        result = _compare(services, novel, chapter, dry_run=True)
    except NovelTranslatorError as error:
        context["unavailable"] = str(error)
    else:
        found = result.chapters[0] if result.chapters else None
        context.update(
            found=found,
            issues=_chapter_issues(result, chapter),
            diff=diff_html(found.diff) if found else "",
            stale_copy=_stale_copy(services, result),
        )
    return templates.TemplateResponse(
        request, "partials/published.html", context
    )


@router.post(
    "/novels/{novel}/chapters/{chapter}/published/import",
    response_class=HTMLResponse,
    name="import-published",
)
def import_published(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[str | None, Form()] = None,
) -> Response:
    """Import the published text as an approved revision of the chapter."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    result = _compare(services, novel, chapter, dry_run=False)
    issues = _chapter_issues(result, chapter)
    if issues:
        raise NovelTranslatorError(issues[0])
    if not result.chapters:
        raise NovelTranslatorError("No approved artifact to compare.")
    return redirect_done(
        novel, chapter, parse_choice(run_choice), "published-imported"
    )
