"""Kakuyomu episode listing and batch translation routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from novel_translator.application.episode_batch import (
    MAX_BATCH_CHAPTERS,
    EnqueueBatchInput,
    EpisodeEntry,
    ListEpisodesInput,
)
from novel_translator.domain.errors import ValidationError
from novel_translator.web.routes.novels import parse_volume
from novel_translator.web.routes.support import require_novel
from novel_translator.web.services import Services

router = APIRouter()


def default_range(entries: tuple[EpisodeEntry, ...]) -> tuple[int, int] | None:
    """Suggest the first translatable chapter and a full batch after it."""
    first = next((e.chapter for e in entries if e.translatable), None)
    if first is None:
        return None
    last = max(e.chapter or 0 for e in entries)
    return first, min(first + MAX_BATCH_CHAPTERS - 1, last)


def _chapter(value: str, field: str) -> int:
    try:
        return int(value.strip())
    except ValueError as error:
        raise ValidationError(f"{field} must be a chapter number.") from error


@router.get(
    "/novels/{novel}/episodes",
    response_class=HTMLResponse,
    name="novel_episodes",
)
def episodes_page(request: Request, novel: str) -> HTMLResponse:
    """List Kakuyomu episodes with local state and a batch range form."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    entries = services.list_episodes.execute(ListEpisodesInput(novel))
    return request.app.state.templates.TemplateResponse(
        request,
        "episodes.html",
        {
            "novel": novel,
            "title": services.novel_title(novel),
            "entries": entries,
            "range": default_range(entries),
            "max_batch": MAX_BATCH_CHAPTERS,
            "volume": services.registry.novel(
                novel
            ).translation.default_volume,
        },
    )


@router.post("/novels/{novel}/episodes/batch", response_class=HTMLResponse)
def enqueue_batch(
    request: Request,
    novel: str,
    first: Annotated[str, Form()],
    last: Annotated[str, Form()],
    volume: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """Enqueue one translation job per new chapter in the range."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    result = services.enqueue_episode_batch.execute(
        EnqueueBatchInput(
            novel,
            _chapter(first, "First"),
            _chapter(last, "Last"),
            parse_volume(volume),
        )
    )
    return request.app.state.templates.TemplateResponse(
        request,
        "episodes_batch.html",
        {
            "novel": novel,
            "title": services.novel_title(novel),
            "result": result,
            "site_registration": services.register_site_title is not None
            and bool(result.enqueued),
        },
    )
