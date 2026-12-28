"""Publication title registration for the novel and translation job pages."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse

from novel_translator.application.site_title import (
    MAX_COVER_BYTES,
    RegisterSiteTitle,
    SiteTitleDetails,
    SiteTitleStatus,
)
from novel_translator.domain.errors import (
    NovelTranslatorError,
    ValidationError,
)
from novel_translator.web.routes.support import require_novel, wants_partial
from novel_translator.web.services import Services

router = APIRouter()


def _registration(
    request: Request, novel: str
) -> tuple[RegisterSiteTitle, SiteTitleDetails]:
    services: Services = request.app.state.services
    require_novel(services, novel)
    registration = services.register_site_title
    if registration is None:
        raise ValidationError("GitHub publication is disabled on this host.")
    config = services.registry.novel(novel)
    work_url = (
        config.kakuyomu_episode_root or config.syosetu_episode_root or ""
    )
    work_url = work_url.rstrip("/").removesuffix("/episodes")
    credits = f"Original work: {work_url}" if work_url else ""
    return registration, SiteTitleDetails(config.title, "", "", "", credits)


def _render(
    request: Request,
    novel: str,
    details: SiteTitleDetails,
    status: SiteTitleStatus | None,
    error: str = "",
) -> HTMLResponse:
    template = (
        "partials/site_title.html"
        if wants_partial(request)
        else "site_title.html"
    )
    return request.app.state.templates.TemplateResponse(
        request,
        template,
        {"novel": novel, "details": details, "status": status, "error": error},
    )


@router.get("/novels/{novel}/site-title", response_class=HTMLResponse)
def site_title(request: Request, novel: str) -> HTMLResponse:
    registration, defaults = _registration(request, novel)
    try:
        status = registration.status(novel)
    except NovelTranslatorError as error:
        return _render(request, novel, defaults, None, str(error))
    return _render(request, novel, defaults, status)


@router.post("/novels/{novel}/site-title", response_class=HTMLResponse)
def submit_site_title(
    request: Request,
    novel: str,
    title: Annotated[str, Form()],
    author: Annotated[str, Form()],
    categories: Annotated[str, Form()] = "",
    synopsis: Annotated[str, Form()] = "",
    credits: Annotated[str, Form()] = "",
    cover: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse:
    registration, _ = _registration(request, novel)
    details = SiteTitleDetails(title, author, categories, synopsis, credits)
    try:
        image = (
            cover.file.read(MAX_COVER_BYTES + 1)
            if cover and cover.filename
            else None
        )
        status = registration.execute(novel, details, image)
    except NovelTranslatorError as error:
        return _render(request, novel, details, SiteTitleStatus(), str(error))
    return _render(request, novel, details, status)
