"""HTTP routes of the ai module. Thin: validation and calls to the service."""

from fastapi import APIRouter

from filamentry.ai import routes_detection, routes_general, routes_proposals

router = APIRouter(prefix="/ai", tags=["ai"])
router.include_router(routes_general.router)
router.include_router(routes_proposals.router)
router.include_router(routes_detection.router)
