import logging
import os
from pathlib import Path

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
_git_bin_dir = (os.getenv("AAISE_GIT_BIN_DIR") or "").strip()
if _git_bin_dir and Path(_git_bin_dir).exists():
    os.environ["PATH"] = f"{_git_bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from src.api.routes.analytics import router as analytics_router
from src.api.routes.health import router as health_router
from src.api.routes.projects import router as projects_router
from src.api.routes.workflow import router as workflow_router
from src.infrastructure.config import settings
from src.infrastructure.db.session import check_database_connection
from src.infrastructure.logging_sanitizer import install_global_log_sanitizer, redact_sensitive_text
from src.infrastructure.observability import install_structured_json_logging, metrics_registry

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    install_global_log_sanitizer()
    install_structured_json_logging()
    check_database_connection()
    if (settings.AAISE_EXECUTION_MODE or "local").strip().lower() == "docker":
        from src.infrastructure.execution.docker_sandbox import DockerSandboxRunner

        reaped = DockerSandboxRunner().reap_orphan_sandboxes()
        logger.info("Startup Docker orphan reap completed: %s", reaped)
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.API_TITLE,
        version=settings.API_VERSION,
        debug=settings.DEBUG,
        lifespan=lifespan,
    )

    @app.exception_handler(Exception)
    async def sanitized_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        safe_msg = redact_sensitive_text(str(exc))
        logger.error("Unhandled API error on %s %s: %s", request.method, request.url.path, safe_msg)
        return JSONResponse(
            status_code=500,
            content={"detail": f"Internal server error: {safe_msg}" if settings.DEBUG else "Internal server error"},
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics_endpoint() -> PlainTextResponse:
        return PlainTextResponse(
            content=metrics_registry.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    app.include_router(health_router, prefix="/api/v1")
    app.include_router(projects_router, prefix="/api/v1")
    app.include_router(workflow_router, prefix="/api/v1")
    app.include_router(analytics_router, prefix="/api/v1")
    return app


app = create_app()
