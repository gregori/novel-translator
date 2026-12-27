"""Novel settings routes: edit translation defaults in the catalog."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from novel_translator.application.novel_settings import NovelSettings
from novel_translator.domain.errors import NovelTranslatorError
from novel_translator.web.routes.novels import kakuyomu_root, parse_volume
from novel_translator.web.routes.support import require_novel
from novel_translator.web.services import Services

router = APIRouter()


def _values(settings: NovelSettings) -> dict[str, str]:
    return {
        "syosetu_work": settings.syosetu_episode_root or "",
        "provider": settings.provider,
        "model": settings.model,
        "volume": str(settings.default_volume or ""),
        "kakuyomu_work": (settings.kakuyomu_episode_root or "").removesuffix(
            "/episodes"
        ),
    }


def _render(
    request: Request,
    settings: NovelSettings,
    values: dict[str, str],
    error: str | None = None,
) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request,
        "novel_settings.html",
        {
            "novel": settings.novel_id,
            "title": settings.title,
            "values": values,
            "error": error,
            "saved": request.query_params.get("saved") == "1",
        },
        status_code=400 if error else 200,
    )


@router.get("/novels/{novel}/settings", response_class=HTMLResponse)
def settings_form(request: Request, novel: str) -> HTMLResponse:
    """Render the editable translation defaults of one novel."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    settings = services.read_novel_settings.execute(novel)
    return _render(request, settings, _values(settings))


@router.post("/novels/{novel}/settings", response_class=HTMLResponse)
def settings_submit(
    request: Request,
    novel: str,
    provider: Annotated[str, Form()] = "",
    model: Annotated[str, Form()] = "",
    volume: Annotated[str, Form()] = "",
    kakuyomu_work: Annotated[str, Form()] = "",
    syosetu_work: Annotated[str, Form()] = "",
) -> Response:
    """Persist the edited defaults, then show the saved settings."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    current = services.read_novel_settings.execute(novel)
    values = {
        "provider": provider.strip(),
        "model": model.strip(),
        "volume": volume.strip(),
        "kakuyomu_work": kakuyomu_work.strip(),
        "syosetu_work": syosetu_work.strip(),
    }
    try:
        services.update_novel_settings.execute(
            NovelSettings(
                novel_id=novel,
                title=current.title,
                provider=values["provider"],
                model=values["model"],
                default_volume=parse_volume(values["volume"]),
                kakuyomu_episode_root=kakuyomu_root(values["kakuyomu_work"]),
                syosetu_episode_root=values["syosetu_work"] or None,
            )
        )
    except NovelTranslatorError as error:
        return _render(request, current, values, str(error))
    return RedirectResponse(
        f"/novels/{novel}/settings?saved=1", status_code=303
    )
