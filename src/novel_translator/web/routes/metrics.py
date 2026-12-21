"""Read-only editorial metrics page for one novel."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from novel_translator.application.novel_metrics import NovelMetricsInput
from novel_translator.application.review_evaluation import (
    ReviewEvaluationInput,
)
from novel_translator.domain.errors import NovelTranslatorError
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


@router.get(
    "/novels/{novel}/metrics/evaluation",
    response_class=HTMLResponse,
    name="review_evaluation",
)
def review_evaluation_panel(request: Request, novel: str) -> HTMLResponse:
    """Replay the reviewer checks on approved chapters and render them."""
    services: Services = request.app.state.services
    require_novel(services, novel)
    try:
        result = services.evaluate_review.execute(ReviewEvaluationInput(novel))
    except NovelTranslatorError as error:
        context: dict[str, object] = {"unavailable": str(error)}
    else:
        context = {"result": result, "novel": novel}
    return request.app.state.templates.TemplateResponse(
        request, "partials/evaluation.html", context
    )
