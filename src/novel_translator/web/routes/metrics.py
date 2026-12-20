"""Read-only editorial metrics page for one novel."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from novel_translator.application.novel_metrics import NovelMetricsInput
from novel_translator.web.routes.support import require_novel
from novel_translator.web.services import Services

router = APIRouter()


@router.get(
    "/novels/{novel}/metrics",
    response_class=HTMLResponse,
    name="novel_metrics",
)
def novel_metrics_page(request: Request, novel: str) -> HTMLResponse:
    """Show edit metrics by model and prompt, and per approved run."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    result = services.novel_metrics.execute(NovelMetricsInput(novel))
    return request.app.state.templates.TemplateResponse(
        request,
        "metrics.html",
        {
            "novel": novel,
            "title": services.novel_title(novel),
            "result": result,
        },
    )
