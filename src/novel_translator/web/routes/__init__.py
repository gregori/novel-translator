"""HTTP route aggregation for the reading and review room."""

from fastapi import APIRouter

from novel_translator.web.routes.actions import router as actions_router
from novel_translator.web.routes.bundles import router as bundles_router
from novel_translator.web.routes.catalog import router as catalog_router
from novel_translator.web.routes.chapter import router as chapter_router
from novel_translator.web.routes.discovery import router as discovery_router
from novel_translator.web.routes.episodes import router as episodes_router
from novel_translator.web.routes.findings import router as findings_router
from novel_translator.web.routes.metrics import router as metrics_router
from novel_translator.web.routes.novel_settings import (
    router as novel_settings_router,
)
from novel_translator.web.routes.novels import router as novels_router
from novel_translator.web.routes.published import router as published_router
from novel_translator.web.routes.site_title import router as site_title_router
from novel_translator.web.routes.support import wants_partial
from novel_translator.web.routes.working_copy import (
    router as working_copy_router,
)

router = APIRouter()
router.include_router(discovery_router)
router.include_router(novels_router)
router.include_router(novel_settings_router)
router.include_router(catalog_router)
router.include_router(metrics_router)
router.include_router(episodes_router)
router.include_router(chapter_router)
router.include_router(working_copy_router)
router.include_router(findings_router)
router.include_router(published_router)
router.include_router(site_title_router)
router.include_router(actions_router)
router.include_router(bundles_router)

__all__ = ["router", "wants_partial"]
