"""Approval, revocation, and export routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, Response

from novel_translator.application.approve import ArtifactApprovalInput
from novel_translator.application.chapter_volume import CorrectVolumeInput
from novel_translator.application.export import (
    ExportArtifactInput,
    PreviewExportInput,
)
from novel_translator.application.publish import PublishExportInput
from novel_translator.domain.errors import (
    NovelTranslatorError,
    ValidationError,
)
from novel_translator.web.routes.novels import parse_volume
from novel_translator.web.routes.support import (
    parse_choice,
    redirect_done,
    require_novel,
    revision_id_for,
    run_id_for,
)
from novel_translator.web.services import Services
from novel_translator.web.viewmodels import render_markdown

router = APIRouter()


def _approval(
    services: Services,
    novel: str,
    chapter: int,
    run_choice: str | None,
    revision: str | None,
    *,
    approve: bool,
) -> Response:
    """Record one approval decision for a revision or the draft."""
    choice = parse_choice(run_choice)
    run_id = run_id_for(services, novel, chapter, choice)
    revision_id = revision_id_for(services, run_id, parse_choice(revision))
    request_input = ArtifactApprovalInput(run_id, revision_id)
    if approve:
        services.approve_artifact.execute(request_input)
    else:
        services.revoke_approval.execute(request_input)
    return redirect_done(
        novel, chapter, choice, "approved" if approve else "revoked"
    )


@router.post(
    "/novels/{novel}/chapters/{chapter}/approval",
    response_class=HTMLResponse,
    name="approve",
)
def approve(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[str | None, Form()] = None,
    revision: Annotated[str | None, Form()] = None,
) -> Response:
    """Approve the selected revision or generated draft."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    return _approval(
        services, novel, chapter, run_choice, revision, approve=True
    )


@router.post(
    "/novels/{novel}/chapters/{chapter}/approval/revoke",
    response_class=HTMLResponse,
    name="revoke",
)
def revoke(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[str | None, Form()] = None,
    revision: Annotated[str | None, Form()] = None,
) -> Response:
    """Revoke approval for the selected revision or generated draft."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    return _approval(
        services, novel, chapter, run_choice, revision, approve=False
    )


@router.post(
    "/novels/{novel}/chapters/{chapter}/volume",
    response_class=HTMLResponse,
    name="volume",
)
def correct_volume(
    request: Request,
    novel: str,
    chapter: int,
    volume: Annotated[str, Form()] = "",
    run_choice: Annotated[str | None, Form()] = None,
) -> Response:
    """Correct the volume exported with the selected run."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    choice = parse_choice(run_choice)
    run_id = run_id_for(services, novel, chapter, choice)
    number = parse_volume(volume)
    if number is None:
        raise ValidationError("Volume must be a positive number.")
    services.correct_volume.execute(CorrectVolumeInput(run_id, number))
    return redirect_done(novel, chapter, choice, "volume")


@router.post(
    "/novels/{novel}/chapters/{chapter}/export",
    response_class=HTMLResponse,
    name="export",
)
def export(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[str | None, Form()] = None,
    revision: Annotated[str | None, Form()] = None,
    overwrite: Annotated[str | None, Form()] = None,
) -> Response:
    """Export the approved revision or draft into the site checkout."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    choice = parse_choice(run_choice)
    run_id = run_id_for(services, novel, chapter, choice)
    revision_id = revision_id_for(services, run_id, parse_choice(revision))
    services.export_artifact.execute(
        ExportArtifactInput(
            run_id=run_id,
            destination=services.export_destination(novel, chapter),
            revision_id=revision_id,
            overwrite=overwrite == "on",
        )
    )
    return redirect_done(novel, chapter, choice, "exported")


@router.post(
    "/novels/{novel}/chapters/{chapter}/publish",
    response_class=HTMLResponse,
    name="publish",
)
def publish(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[str | None, Form()] = None,
    revision: Annotated[str | None, Form()] = None,
) -> Response:
    """Open a novels-site pull request for the approved artifact."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    publisher = services.publish_export
    if publisher is None:
        raise NovelTranslatorError(
            "Publication is not configured: this server was started "
            "without a GitHub token. "
            "Download the approved Markdown and commit it manually."
        )
    choice = parse_choice(run_choice)
    run_id = run_id_for(services, novel, chapter, choice)
    revision_id = revision_id_for(services, run_id, parse_choice(revision))
    result = publisher.execute(
        PublishExportInput(
            run_id=run_id,
            novel=novel,
            chapter=chapter,
            revision_id=revision_id,
        )
    )
    if result.created:
        return redirect_done(novel, chapter, choice, "published")
    return redirect_done(novel, chapter, choice, "already-published")


def _preview_content(
    services: Services,
    novel: str,
    chapter: int,
    run_choice: int | None,
    revision: int | None,
) -> str:
    """Render one approved artifact without writing to the checkout."""
    run_id = run_id_for(services, novel, chapter, run_choice)
    revision_id = revision_id_for(services, run_id, revision)
    preview = services.preview_export.execute(
        PreviewExportInput(run_id=run_id, revision_id=revision_id)
    )
    return preview.content


def _export_filename(services: Services, novel: str, chapter: int) -> str:
    """Derive the download filename from the configured template."""
    return services.export_filename(novel, chapter)


@router.get(
    "/novels/{novel}/chapters/{chapter}/export/preview",
    response_class=HTMLResponse,
    name="export-preview",
)
def export_preview(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[int | None, Query()] = None,
    revision: Annotated[int | None, Query()] = None,
) -> Response:
    """Show the approved Markdown rendered and ready to copy."""
    services: Services = request.app.state.services
    templates = request.app.state.templates
    require_novel(services, novel)
    content = _preview_content(services, novel, chapter, run_choice, revision)
    return templates.TemplateResponse(
        request,
        "partials/export_preview.html",
        {"content": content, "rendered": render_markdown(content)},
    )


@router.get(
    "/novels/{novel}/chapters/{chapter}/export/download",
    name="export-download",
)
def export_download(
    request: Request,
    novel: str,
    chapter: int,
    run_choice: Annotated[int | None, Query()] = None,
    revision: Annotated[int | None, Query()] = None,
) -> Response:
    """Download the approved Markdown as a novels-site file."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    content = _preview_content(services, novel, chapter, run_choice, revision)
    filename = _export_filename(services, novel, chapter)
    return Response(
        content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
