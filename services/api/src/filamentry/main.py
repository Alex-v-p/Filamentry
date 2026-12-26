"""The HTTP application: ``uvicorn filamentry.main:app``."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute

from filamentry.auth.dependencies import require_owner
from filamentry.auth.setup_code_log import log_setup_code_at_start
from filamentry.core.correlation import CorrelationMiddleware
from filamentry.core.errors import PROBLEM_RESPONSES, install_error_handlers
from filamentry.core.logs import configure_logging
from filamentry.modules import PROTECTED_ROUTERS, PUBLIC_ROUTERS, build_undo_registry
from filamentry.system import health_router
from filamentry.system import router as system_router

API_PREFIX = "/api/v1"


def _operation_id(route: APIRoute) -> str:
    """Stable, readable names for the generated client: ``library_list_models``."""
    return f"{route.tags[0]}_{route.name}" if route.tags else route.name


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Before the first request, so it may block.
    log_setup_code_at_start()

    yield


def create_app() -> FastAPI:
    configure_logging()

    app = FastAPI(
        title="Filamentry API",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
        generate_unique_id_function=_operation_id,
    )
    app.add_middleware(CorrelationMiddleware)
    install_error_handlers(app)
    # The routes read it with ``core.undo.UndoRegistryDep``.
    app.state.undo_registry = build_undo_registry()

    api = APIRouter(prefix=API_PREFIX, responses=PROBLEM_RESPONSES)

    for router in PUBLIC_ROUTERS:
        api.include_router(router)
    for router in [system_router, *PROTECTED_ROUTERS]:
        api.include_router(router, dependencies=[Depends(require_owner)])

    app.include_router(health_router)
    app.include_router(api)

    return app


app = create_app()
