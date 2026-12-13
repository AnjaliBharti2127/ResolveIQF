import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.errors import install_error_handlers
from app.logging import configure_logging, request_id_var

log = logging.getLogger("resolveiq")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    from app.tools.sandbox_tools import ensure_sandbox_data
    ensure_sandbox_data()
    stop = threading.Event()
    worker_thread = None
    if settings.worker_enabled and settings.environment != "test":
        from app.jobs.worker import run_forever
        worker_thread = threading.Thread(target=run_forever, args=(stop,), name="job-worker", daemon=True)
        worker_thread.start()
    log.info("startup", extra={"environment": settings.environment, "auth_mode": settings.auth_mode,
                               "sandbox_mode": settings.sandbox_mode, "worker": bool(worker_thread)})
    yield
    stop.set()
    if worker_thread:
        worker_thread.join(timeout=10)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="ResolveIQ API", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json")
    install_error_handlers(app)
    from app.agent import effects  # noqa: F401  (registers approval effects before any decision is made)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Org-Id", "X-Request-Id"],
                       expose_headers=["X-Request-Id"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-Id"] = rid
        if request.url.path not in ("/api/v1/health",):
            log.info("request", extra={"request_id": rid, "method": request.method, "path": request.url.path,
                                       "status": response.status_code,
                                       "duration_ms": round((time.perf_counter() - start) * 1000, 1)})
        return response

    from app.routers import approvals, evals, inbox, issues, knowledge, metrics, org, prds, sandbox, system
    api = APIRouter(prefix="/api/v1")
    for r in (system.router, org.router, issues.router, issues.runs_router, approvals.router, knowledge.router,
              inbox.router, prds.router, prds.conflicts_router, prds.tickets_router, sandbox.router,
              metrics.router, evals.router):
        api.include_router(r)
    app.include_router(api)
    return app


app = create_app()
