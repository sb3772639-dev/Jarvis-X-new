"""FastAPI error model — RFC 7807 problem+json responses."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Application error mapped to problem+json."""

    def __init__(
        self,
        status: int,
        detail: str,
        *,
        type_: str = "about:blank",
        title: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.type = type_
        self.title = title or _default_title(status)
        self.extra = extra or {}


def _default_title(status: int) -> str:
    return {
        400: "Bad Request",
        401: "Unauthorized",
        403: "Forbidden",
        404: "Not Found",
        409: "Conflict",
        413: "Payload Too Large",
        422: "Unprocessable Entity",
        429: "Too Many Requests",
        500: "Internal Server Error",
        502: "Bad Gateway",
        503: "Service Unavailable",
    }.get(status, "Error")


class NotFound(AppError):
    """Cross-tenant or missing resources both surface as 404 (no existence leaks)."""

    def __init__(self, resource: str = "Resource") -> None:
        super().__init__(404, f"{resource} not found.", type_="not-found", title="Not Found")


class Forbidden(AppError):
    def __init__(self, detail: str = "You do not have permission to do that.") -> None:
        super().__init__(403, detail, type_="forbidden", title="Forbidden")


class Unauthorized(AppError):
    def __init__(self, detail: str = "Authentication required.") -> None:
        super().__init__(401, detail, type_="unauthorized", title="Unauthorized")


class RateLimited(AppError):
    def __init__(self, detail: str = "Too many requests. Please slow down.") -> None:
        super().__init__(429, detail, type_="rate-limited", title="Too Many Requests")


class ValidationFailed(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(422, detail, type_="validation-error", title="Unprocessable Entity")


class Conflict(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(409, detail, type_="conflict", title="Conflict")


class ApprovalRequired(AppError):
    """Raised when an agent/user triggers an action needing human approval."""

    def __init__(self, approval_id: str, action: str) -> None:
        super().__init__(
            409,
            f"Action '{action}' requires human approval before it can run.",
            type_="approval-required",
            title="Approval Required",
            extra={"approval_id": approval_id, "action": action},
        )


class EmergencyStopActive(AppError):
    def __init__(self) -> None:
        super().__init__(
            503,
            "Emergency stop is active for this organization. Agent execution is halted.",
            type_="emergency-stop",
            title="Emergency Stop Active",
        )


def _problem(request: Request, exc: AppError) -> JSONResponse:
    body: dict[str, Any] = {
        "type": exc.type,
        "title": exc.title,
        "status": exc.status,
        "detail": exc.detail,
        "instance": str(request.url.path),
    }
    body.update(exc.extra)
    return JSONResponse(status_code=exc.status, content=body, media_type="application/problem+json")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        if exc.status >= 500:
            logger.exception("AppError: %s", exc.detail)
        return _problem(request, exc)

    from fastapi.exceptions import RequestValidationError
    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5]
        )
        return _problem(
            request,
            ValidationFailed(details or "Invalid request payload."),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status = exc.status_code
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        if status == 404:
            return _problem(request, NotFound("Resource"))
        if status == 405:
            return _problem(request, AppError(405, "Method not allowed.", title="Method Not Allowed"))
        return _problem(request, AppError(status, detail))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return _problem(
            request,
            AppError(500, "An unexpected error occurred. The incident was logged.", title="Internal Server Error"),
        )
