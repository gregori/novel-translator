"""Automatic reviewer findings for one chapter: list and dismiss."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from novel_translator.application.review_checks import (
    DismissFindingInput,
    ReviewChecksInput,
)
from novel_translator.application.working_copy import GetWorkingCopyInput
from novel_translator.domain.errors import NovelTranslatorError
from novel_translator.domain.review_checks import finding_target
from novel_translator.web.routes.support import (
    chapter_urls,
    parse_choice,
    require_novel,
    run_id_for,
)
from novel_translator.web.services import Services

router = APIRouter()


def _panel(
    request: Request, novel: str, chapter: int, run_choice: int | None
) -> HTMLResponse:
    """Check the working copy, or the draft without one, and render."""
    services: Services = request.app.state.services
    templates = request.app.state.templates
    urls = chapter_urls(novel, chapter, run_choice)
    try:
        run_id = run_id_for(services, novel, chapter, run_choice)
        copy = services.get_working_copy.execute(GetWorkingCopyInput(run_id))
        result = services.review_checks.execute(
            ReviewChecksInput(run_id, copy.content if copy else None)
        )
    except NovelTranslatorError as error:
        return templates.TemplateResponse(
            request,
            "partials/findings.html",
            {"unavailable": str(error), "urls": urls},
        )
    return templates.TemplateResponse(
        request,
        "partials/findings.html",
        {
            "result": result,
            "editable": copy is not None,
            "targets": [finding_target(f) for f in result.findings],
            "urls": urls,
            "run_choice": run_choice,
        },
    )


@router.get(
    "/novels/{novel}/chapters/{chapter}/findings",
    response_class=HTMLResponse,
    name="findings",
)
def findings_panel(
    request: Request, novel: str, chapter: int, run_choice: int | None = None
) -> HTMLResponse:
    """Render the reviewer findings for the chapter's editable text."""
    require_novel(request.app.state.services, novel)
    return _panel(request, novel, chapter, run_choice)


@router.post(
    "/novels/{novel}/chapters/{chapter}/findings/dismiss",
    response_class=HTMLResponse,
    name="dismiss-finding",
)
def dismiss_finding(
    request: Request,
    novel: str,
    chapter: int,
    rule: Annotated[str, Form()],
    target: Annotated[str, Form()],
    run_choice: Annotated[str | None, Form()] = None,
) -> HTMLResponse:
    """Hide one finding for this run and render the refreshed panel."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    choice = parse_choice(run_choice)
    run_id = run_id_for(services, novel, chapter, choice)
    services.dismiss_finding.execute(DismissFindingInput(run_id, rule, target))
    return _panel(request, novel, chapter, choice)
