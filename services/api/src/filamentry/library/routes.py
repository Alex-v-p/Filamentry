"""HTTP routes of the library module. Thin: validation and calls to the service."""

from fastapi import APIRouter

from filamentry.library.routes_files import router as files_router
from filamentry.library.routes_models import router as models_router
from filamentry.library.routes_parts import router as parts_router

router = APIRouter(prefix="/library", tags=["library"])

for sub_router in (models_router, parts_router, files_router):
    router.include_router(sub_router)
