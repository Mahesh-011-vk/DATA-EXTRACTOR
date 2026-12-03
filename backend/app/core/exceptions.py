from __future__ import annotations

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.core.logging import get_logger, request_id_var

logger = get_logger(__name__)


class AppError(Exception):
    """Base domain exception mapped to safe structured API error payloads."""

    def __init__(self, code: str, message: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class AuthenticationError(AppError):
    def __init__(self, message: str = "Authentication required.", code: str = "authentication_required") -> None:
        super().__init__(code=code, message=message, status_code=status.HTTP_401_UNAUTHORIZED)


class AuthorizationDeniedError(AppError):
    def __init__(self, message: str = "You do not have permission to access this resource.") -> None:
        super().__init__(code="forbidden", message=message, status_code=status.HTTP_403_FORBIDDEN)


class ResourceNotFoundError(AppError):
    def __init__(self, message: str = "Requested resource was not found.") -> None:
        super().__init__(code="not_found", message=message, status_code=status.HTTP_404_NOT_FOUND)


class ValidationRejectedError(AppError):
    def __init__(self, message: str, code: str = "validation_rejected", status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


class QuarantinedFileError(AppError):
    def __init__(self, message: str = "File is quarantined pending malware verification.") -> None:
        super().__init__(code="file_quarantined", message=message, status_code=status.HTTP_423_LOCKED)


class RateLimitExceededError(AppError):
    def __init__(self, message: str = "Too many requests. Please try again later.") -> None:
        super().__init__(code="rate_limit_exceeded", message=message, status_code=status.HTTP_429_TOO_MANY_REQUESTS)


class ConflictError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(code="conflict", message=message, status_code=status.HTTP_409_CONFLICT)


class ProviderNotConfiguredError(AppError):
    def __init__(self, message: str = "Required provider is not configured.") -> None:
        super().__init__(code="provider_not_configured", message=message, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def build_error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": message,
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id_var.get("-"),
            },
        },
    )


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return build_error_response(exc.status_code, exc.code, exc.message)


async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) else "Request error."
    return build_error_response(exc.status_code, f"http_{exc.status_code}", detail)


async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_exception", exc_type=exc.__class__.__name__)
    return build_error_response(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_server_error",
        "An unexpected server error occurred.",
    )
