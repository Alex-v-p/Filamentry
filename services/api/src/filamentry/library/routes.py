"""HTTP routes of the library module. Thin: validation and calls to the service."""

from fastapi import APIRouter

from filamentry.library.routes_browse import router as browse_router
from filamentry.library.routes_bulk import router as bulk_router
from filamentry.library.routes_files import router as files_router
from filamentry.library.routes_models import router as models_router
from filamentry.library.routes_names import router as names_router
from filamentry.library.routes_page import router as page_router
from filamentry.library.routes_part_rules import router as part_rules_router
from filamentry.library.routes_parts import router as parts_router

router = APIRouter(prefix="/library", tags=["library"])

for sub_router in (
    browse_router,
    models_router,
    page_router,
    parts_router,
    part_rules_router,
    names_router,
    bulk_router,
    files_router,
):
    router.include_router(sub_router)
