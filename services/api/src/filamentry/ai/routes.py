"""HTTP routes of the ai module, one router per part. Thin: validation and calls to the service.

The shapes are final. A route that answers 501 ``not_built_yet`` waits for its part: building it
means giving ``run_once`` its operation, or replacing the call of ``not_built_yet``.
"""

from fastapi import APIRouter

from filamentry.ai import (
    routes_ask,
    routes_detection,
    routes_general,
    routes_meaning,
    routes_tags,
    routes_trials,
)

router = APIRouter(prefix="/ai", tags=["ai"])
router.include_router(routes_general.router)
router.include_router(routes_ask.router)
router.include_router(routes_tags.router)
router.include_router(routes_meaning.router)
router.include_router(routes_detection.router)
router.include_router(routes_trials.router)
