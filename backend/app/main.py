"""JARVIS X ENTERPRISE — FastAPI application factory."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1 import api_router
from app.core.config import settings
from app.core.database import close_db, init_db
from app.core.errors import register_error_handlers
from app.core.ratelimit import limit_api

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("jarvis")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting %s (%s)", settings.app_name, settings.app_env)
    await init_db()
    from app.core.seed import ensure_seed_data

    await ensure_seed_data()

    # Background workflow scheduler — runs `schedule`-triggered workflows.
    scheduler_stop = asyncio.Event()
    scheduler_task: asyncio.Task | None = None
    if settings.scheduler_enabled:
        from app.core.scheduler import scheduler_loop

        scheduler_task = asyncio.create_task(scheduler_loop(scheduler_stop))

    yield

    if scheduler_task:
        scheduler_stop.set()
        try:
            await asyncio.wait_for(scheduler_task, timeout=10)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            scheduler_task.cancel()
    await close_db()
    logger.info("Shutdown complete.")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "Multi-tenant AI operating platform for companies: agents, CRM, HR, "
            "finance, workflows, documents, billing and security."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # --- middleware ---
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            settings.app_base_url,
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    if settings.is_prod:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=["localhost", "127.0.0.1", "*your-domain.com*"],
        )

    @app.middleware("http")
    async def request_guard(request: Request, call_next):
        request.state.request_id = _request_id()
        started = time.perf_counter()
        # Rate limit all API traffic (auth has its own stricter bucket)
        path = request.url.path
        if path.startswith("/api/"):
            if not path.startswith("/api/v1/auth/"):
                limit_api(request)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if settings.is_prod:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        if path.startswith("/api/"):
            logger.info("%s %s -> %s (%sms)", request.method, path,
                        response.status_code, elapsed_ms)
        return response

    register_error_handlers(app)
    app.include_router(api_router, prefix="/api/v1")

    @app.get("/")
    async def api_root():
        return {
            "name": settings.app_name,
            "api": "v1",
            "docs": "/docs",
            "health": "/api/v1/health",
        }

    @app.get("/openapi.json", include_in_schema=False)
    async def openapi_public():
        return app.openapi()

    return app


def _request_id() -> str:
    import uuid

    return uuid.uuid4().hex[:16]


app = create_app()
