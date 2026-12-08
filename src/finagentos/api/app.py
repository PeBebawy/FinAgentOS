"""FastAPI application factory for the local FinAgentOS workspace.

The application reuses the existing services: it never computes a financial
value in a route.  The server binds to loopback, validates ``Host``/``Origin``,
requires a per-process token for state-changing requests and maps every
failure onto one stable error envelope.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from finagentos import __version__
from finagentos.agent.errors import AgentError
from finagentos.api.config import API_PREFIX, API_SCHEMA_VERSION, ApiConfig
from finagentos.api.errors import ApiError, error_payload
from finagentos.api.middleware import LocalRequestBoundary
from finagentos.api.routes_advanced import router as advanced_router
from finagentos.api.routes_agent import router as agent_router
from finagentos.api.routes_core import router as core_router
from finagentos.api.routes_financial import router as financial_router
from finagentos.api.routes_reports import router as reports_router
from finagentos.api.security import OperationGuard, WorkspaceRegistry
from finagentos.app.errors import AppError
from finagentos.data.errors import DataError
from finagentos.domain.errors import DomainError
from finagentos.ingest.errors import IngestError
from finagentos.kernel.errors import KernelError
from finagentos.report.errors import ReportError

__all__ = ["create_app", "default_config"]

_LOGGER = logging.getLogger("finagentos.api")

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def default_config(workspace_root: Path | None = None) -> ApiConfig:
    """Return a loopback configuration rooted at the documented location."""
    root = workspace_root or Path("finagentos-workspaces")
    mappings = Path("mappings")
    return ApiConfig(
        workspace_root=root,
        mappings_dir=mappings if mappings.is_dir() else None,
    )


def _safe_message(message: str, root: Path) -> str:
    """Remove a local filesystem location from a client-visible message."""
    return message.replace(str(root), "<workspace-root>")


def _validation_payload(error: RequestValidationError) -> dict[str, Any]:
    """Return a validation envelope without echoing raw input values."""
    details = []
    for item in error.errors():
        details.append(
            {
                "location": [str(part) for part in item.get("loc", ())],
                "message": str(item.get("msg", "invalid value")),
                "type": str(item.get("type", "value_error")),
            }
        )
    return {
        "schema_version": API_SCHEMA_VERSION,
        "error": {
            "code": "E_VALIDATION",
            "message": "the request does not match the documented schema",
            "detail": {"errors": details},
        },
    }


def create_app(config: ApiConfig | None = None) -> Any:
    """Build the FastAPI application."""
    from fastapi import FastAPI

    cfg = config or default_config()

    @contextlib.asynccontextmanager
    async def lifespan(_app: Any) -> AsyncIterator[None]:
        cfg.workspace_root.mkdir(parents=True, exist_ok=True)
        _LOGGER.info(
            "local API ready on %s:%s (root configured=%s)",
            cfg.host,
            cfg.port,
            cfg.workspace_root.is_dir(),
        )
        yield
        _LOGGER.info("local API stopped")

    app = FastAPI(
        title="FinAgentOS local API",
        version=__version__,
        description="Deterministic financial workspace API. Loopback only; "
        "money crosses the wire as canonical decimal strings.",
        docs_url=None,
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        lifespan=lifespan,
    )
    app.state.config = cfg
    app.state.registry = WorkspaceRegistry(cfg.workspace_root)
    app.state.guard = OperationGuard()
    app.add_middleware(LocalRequestBoundary, config=cfg)

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=error_payload(error),
            headers=_SECURITY_HEADERS,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422, content=_validation_payload(error), headers=_SECURITY_HEADERS
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        code = "E_NOT_FOUND" if error.status_code == 404 else "E_HTTP_ERROR"
        return JSONResponse(
            status_code=error.status_code,
            content=error_payload(
                ApiError(
                    code=code,
                    message=str(error.detail),
                    status_code=error.status_code,
                )
            ),
            headers=_SECURITY_HEADERS,
        )

    @app.exception_handler(Exception)
    async def unexpected_handler(_request: Request, error: Exception) -> JSONResponse:
        mapped: tuple[str, int] | None = None
        if isinstance(error, (AppError, DataError, VerifierError, IngestError, ReportError)):
            mapped = ("E_APPLICATION_ERROR", 400)
        elif isinstance(error, (KernelError, DomainError)):
            mapped = ("E_VALIDATION", 422)
        elif isinstance(error, AgentError):
            mapped = ("E_AGENT_ERROR", 409)
        if mapped is not None:
            return JSONResponse(
                status_code=mapped[1],
                content=error_payload(
                    ApiError(
                        code=mapped[0],
                        message=_safe_message(str(error), cfg.workspace_root),
                        status_code=mapped[1],
                    )
                ),
                headers=_SECURITY_HEADERS,
            )
        _LOGGER.exception("unhandled API error: %s", type(error).__name__)
        return JSONResponse(
            status_code=500,
            content=error_payload(
                ApiError(
                    code="E_INTERNAL",
                    message="an internal error occurred; no detail is exposed",
                    status_code=500,
                )
            ),
            headers=_SECURITY_HEADERS,
        )

    app.include_router(core_router)
    app.include_router(financial_router)
    app.include_router(advanced_router)
    app.include_router(agent_router)
    app.include_router(reports_router)

    dist = _ui_dist()
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="ui")
    else:
        app.include_router(_root_router())
    return app


def _root_router() -> Any:
    """Return a tiny router carrying the API-description root route."""
    from fastapi import APIRouter

    router = APIRouter()

    @router.get("/")
    def root() -> dict[str, Any]:
        """Describe the local API when no UI bundle is installed."""
        return {
            "schema_version": API_SCHEMA_VERSION,
            "name": "FinAgentOS local API",
            "openapi": f"{API_PREFIX}/openapi.json",
            "ui_installed": False,
        }

    return router


# Imported late to keep the module import graph obvious.
from finagentos.verify.errors import VerificationError as VerifierError  # noqa: E402


def _ui_dist() -> Path:
    """Return the installed UI dist directory."""
    return Path(__file__).resolve().parent.parent / "ui" / "dist"


def main() -> int:
    """Run the local API with uvicorn (used by ``python -m finagentos.api``)."""
    import uvicorn

    cfg = default_config()
    app = create_app(cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0
