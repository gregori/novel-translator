"""Private discovery routes with an explicit registration preview."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from novel_translator.application.discovery import (
    DiscoveryFilter,
    export_csv,
    filter_catalogue,
)
from novel_translator.domain.errors import ValidationError
from novel_translator.web.services import Services

router = APIRouter()
MAX_IMPORT_BYTES = 5_000_000
PAGE_SIZE = 30


def _services(request: Request) -> Services:
    return request.app.state.services


def _criteria(query: str, decision: str, priority: str) -> DiscoveryFilter:
    if decision not in ("", "candidate", "recheck", "excluded"):
        raise ValidationError("Unknown discovery decision.")
    if priority not in ("", "high", "medium", "low"):
        raise ValidationError("Unknown discovery priority.")
    return DiscoveryFilter(
        query,
        decision if decision else None,
        priority if priority else None,
    )


def _page(
    request: Request,
    criteria: DiscoveryFilter,
    error: str | None = None,
    page: int = 1,
) -> HTMLResponse:
    services = _services(request)
    catalogue = services.discovery.catalog()
    candidates = filter_catalogue(catalogue, criteria)
    last_page = max(1, (len(candidates) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(page, 1), last_page)
    start = (page - 1) * PAGE_SIZE
    entries = [
        (candidate, services.discovery_registered(candidate))
        for candidate in candidates[start : start + PAGE_SIZE]
    ]
    params = {
        "q": criteria.query,
        "decision": criteria.decision or "",
        "priority": criteria.priority or "",
    }
    totals = {"candidate": 0, "recheck": 0, "excluded": 0}
    if catalogue:
        for candidate in catalogue.candidates:
            totals[candidate.decision] += 1
    response: HTMLResponse = request.app.state.templates.TemplateResponse(
        request,
        "discovery.html",
        {
            "entries": entries,
            "catalogue": catalogue,
            "criteria": criteria,
            "error": error,
            "totals": totals,
            "matching_count": len(candidates),
            "page": page,
            "last_page": last_page,
            "previous": urlencode({**params, "page": page - 1}),
            "next": urlencode({**params, "page": page + 1}),
            "export_query": urlencode(params),
        },
        status_code=400 if error else 200,
    )
    return response


@router.get("/discovery", response_class=HTMLResponse)
def discovery_page(
    request: Request,
    q: str = "",
    decision: str = "",
    priority: str = "",
    page: int = 1,
) -> HTMLResponse:
    return _page(request, _criteria(q, decision, priority), page=page)


@router.post("/discovery/import", response_class=HTMLResponse)
def import_discovery(
    request: Request,
    file: Annotated[UploadFile, File()],
) -> Response:
    try:
        data = file.file.read(MAX_IMPORT_BYTES + 1)
        if len(data) > MAX_IMPORT_BYTES:
            raise ValidationError("Discovery JSON must be at most 5 MB.")
        _services(request).discovery.import_json(data)
    except ValidationError as error:
        return _page(request, DiscoveryFilter(), str(error))
    return RedirectResponse("/discovery", status_code=303)


@router.get("/discovery/export.csv")
def discovery_csv(
    request: Request,
    q: str = "",
    decision: str = "",
    priority: str = "",
) -> Response:
    candidates = _services(request).discovery.list(
        _criteria(q, decision, priority)
    )
    return Response(
        "\ufeff" + export_csv(candidates),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="discovery.csv"'
        },
    )


@router.get("/discovery/export.json")
def discovery_json(request: Request) -> Response:
    catalogue = _services(request).discovery.catalog()
    if catalogue is None:
        raise ValidationError("No discovery catalogue has been imported.")
    return Response(
        catalogue.model_dump_json(indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="discovery.json"'
        },
    )
