"""Automatic reviewer findings for one chapter: list and dismiss."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from novel_translator.application.review_checks import (
    DismissFindingInput,
    ReviewChecksInput,
)
from novel_translator.application.review_versions import (
    DRAFT,
    WORKING,
    ReviewVersionInput,
)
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


def _version_label(key: str) -> str:
    if key == WORKING:
        return "working copy (saved)"
    if key == DRAFT:
        return "generated draft"
    return f"revision {key}"


def _panel(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: int | None,
    version: str | None,
) -> HTMLResponse:
    """Check the selected version, the newest by default, and render."""
    services: Services = request.app.state.services
    templates = request.app.state.templates
    urls = chapter_urls(novel, chapter, run_choice)
    try:
        run_id = run_id_for(services, novel, chapter, run_choice)
        selected = services.read_review_version.execute(
            ReviewVersionInput(run_id, version or None)
        )
        result = services.review_checks.execute(
            ReviewChecksInput(run_id, selected.content)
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
            "editable": selected.key == WORKING,
            "version_label": _version_label(selected.key),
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
    request: Request,
    novel: str,
    chapter: int,
    run_choice: int | None = None,
    version: str | None = None,
) -> HTMLResponse:
    """Render the reviewer findings for one version of the chapter."""
    require_novel(request.app.state.services, novel)
    return _panel(request, novel, chapter, run_choice, version)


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
    version: Annotated[str | None, Form()] = None,
) -> HTMLResponse:
    """Hide one finding for this run and render the refreshed panel."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    choice = parse_choice(run_choice)
    run_id = run_id_for(services, novel, chapter, choice)
    services.dismiss_finding.execute(DismissFindingInput(run_id, rule, target))
    return _panel(request, novel, chapter, choice, version)
