"""JARVIS X ENTERPRISE — FastAPI application factory."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.core.config import settings
from app.core.database import close_db, init_db
from app.core.errors import AppError, register_error_handlers
from app.core.ratelimit import limit_api

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("jarvis")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_prod:
        _validate_production_settings()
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

    # System-sleep resume detection (§15) — wake par stale DB pool /
    # Redis client reset. Test env me OFF: wahan :memory: DB ka dispose
    # chal rahi test data phenk dega.
    resume_stop = asyncio.Event()
    resume_task: asyncio.Task | None = None
    if settings.app_env != "test":
        from app.core.resume import resume_watcher

        resume_task = asyncio.create_task(resume_watcher(resume_stop))

    yield

    resume_stop.set()
    if resume_task:
        try:
            await asyncio.wait_for(resume_task, timeout=5)
        except (TimeoutError, asyncio.CancelledError):
            resume_task.cancel()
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
    cors_origins = {settings.app_base_url}
    if not settings.is_prod:
        cors_origins.update({"http://localhost:3000", "http://127.0.0.1:3000"})
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    if settings.is_prod:
        hosts = {
            host.strip()
            for host in settings.trusted_hosts.split(",")
            if host.strip()
        }
        for base_url in (settings.app_base_url, settings.api_base_url):
            hostname = urlsplit(base_url).hostname
            if hostname:
                hosts.add(hostname)
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=sorted(hosts),
        )

    @app.middleware("http")
    async def request_guard(request: Request, call_next):
        request.state.request_id = _request_id()
        started = time.perf_counter()
        # Rate limit all API traffic (auth has its own stricter bucket)
        path = request.url.path
        if path.startswith("/api/"):
            if not path.startswith("/api/v1/auth/"):
                try:
                    limit_api(request)
                except AppError as exc:
                    response = JSONResponse(
                        status_code=exc.status,
                        media_type="application/problem+json",
                        content={
                            "type": exc.type,
                            "title": exc.title,
                            "status": exc.status,
                            "detail": exc.detail,
                            "instance": path,
                        },
                    )
                    response.headers["X-Request-ID"] = request.state.request_id
                    response.headers["X-Content-Type-Options"] = "nosniff"
                    response.headers["X-Frame-Options"] = "DENY"
                    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                    if settings.is_prod:
                        response.headers["Strict-Transport-Security"] = (
                            "max-age=31536000; includeSubDomains"
                        )
                    return response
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


def _validate_production_settings() -> None:
    """Reject the shipped development defaults before serving production traffic."""
    problems: list[str] = []
    for name, value in (
        ("SECRET_KEY", settings.secret_key),
        ("JWT_SECRET_KEY", settings.jwt_secret_key),
    ):
        if len(value) < 32 or value.startswith("dev-only-") or value.startswith("change-me"):
            problems.append(f"{name} must be a unique secret of at least 32 characters")
    if settings.secret_key == settings.jwt_secret_key:
        problems.append("SECRET_KEY and JWT_SECRET_KEY must be different")

    for name, value in (
        ("APP_BASE_URL", settings.app_base_url),
        ("API_BASE_URL", settings.api_base_url),
    ):
        if not value.lower().startswith("https://"):
            problems.append(f"{name} must use HTTPS in production")

    if not settings.database_url.startswith("postgresql+"):
        problems.append("DATABASE_URL must use PostgreSQL in production")
    if not settings.redis_url:
        problems.append("REDIS_URL is required for shared production rate limits")
    if not settings.credentials_key:
        problems.append("CREDENTIALS_KEY is required to encrypt stored integration secrets")
    else:
        try:
            from cryptography.fernet import Fernet

            Fernet(settings.credentials_key.encode())
        except Exception:
            problems.append("CREDENTIALS_KEY must be a valid Fernet key")

    if problems:
        raise RuntimeError("Invalid production configuration: " + "; ".join(problems))


app = create_app()
