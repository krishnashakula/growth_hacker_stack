"""Error handling module for the analytics fetcher service."""

import logging
from typing import Any, Dict, Optional, Union

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class ErrorResponse(BaseModel):
    """Standard error response model."""

    error: str
    detail: Optional[str] = None
    code: Optional[str] = None
    path: Optional[str] = None
    timestamp: str


class ErrorHandler:
    """Centralized error handling for the application."""

    @staticmethod
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Handle validation errors."""
        from datetime import datetime

        errors = []
        for error in exc.errors():
            error_location = " -> ".join(str(loc) for loc in error["loc"])
            errors.append(
                {
                    "location": error_location,
                    "message": error["msg"],
                    "type": error["type"],
                }
            )

        logger.warning(f"Validation error at {request.url.path}: {errors}")

        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=ErrorResponse(
                error="Validation Error",
                detail="Request validation failed",
                code="VALIDATION_ERROR",
                path=request.url.path,
                timestamp=datetime.utcnow().isoformat(),
            ).dict(),
        )

    @staticmethod
    async def http_exception_handler(
        request: Request, exc: Union[HTTPException, StarletteHTTPException]
    ) -> JSONResponse:
        """Handle HTTP exceptions."""
        from datetime import datetime

        logger.warning(
            f"HTTP error {exc.status_code} at {request.url.path}: {exc.detail}"
        )

        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(
                error=str(exc.detail),
                code=f"HTTP_{exc.status_code}",
                path=request.url.path,
                timestamp=datetime.utcnow().isoformat(),
            ).dict(),
        )

    @staticmethod
    async def default_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        """Handle unexpected exceptions."""
        from datetime import datetime

        # Log the full error with traceback
        logger.error(
            f"Unexpected error at {request.url.path}",
            exc_info=(type(exc), exc, exc.__traceback__),
        )

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=ErrorResponse(
                error="Internal Server Error",
                detail=(
                    "An unexpected error occurred"
                    if not isinstance(exc, HTTPException)
                    else str(exc)
                ),
                code="INTERNAL_ERROR",
                path=request.url.path,
                timestamp=datetime.utcnow().isoformat(),
            ).dict(),
        )


class APIError(Exception):
    """Base API error class."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        self.message = message
        self.status_code = status_code
        self.code = code or "API_ERROR"
        self.details = details
        super().__init__(message)


class ValidationError(APIError):
    """Validation error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            details=details,
        )


class AuthenticationError(APIError):
    """Authentication error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTHENTICATION_ERROR",
            details=details,
        )


class AuthorizationError(APIError):
    """Authorization error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="AUTHORIZATION_ERROR",
            details=details,
        )


class NotFoundError(APIError):
    """Resource not found error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOT_FOUND_ERROR",
            details=details,
        )


class RateLimitError(APIError):
    """Rate limit exceeded error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="RATE_LIMIT_ERROR",
            details=details,
        )


class DatabaseError(APIError):
    """Database error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="DATABASE_ERROR",
            details=details,
        )


class CacheError(APIError):
    """Cache error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="CACHE_ERROR",
            details=details,
        )


class ExternalAPIError(APIError):
    """External API error."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="EXTERNAL_API_ERROR",
            details=details,
        )


def setup_error_handlers(app):
    """Set up error handlers for the application."""
    app.add_exception_handler(
        RequestValidationError, ErrorHandler.validation_exception_handler
    )
    app.add_exception_handler(
        StarletteHTTPException, ErrorHandler.http_exception_handler
    )
    app.add_exception_handler(
        HTTPException, ErrorHandler.http_exception_handler
    )
    app.add_exception_handler(
        Exception, ErrorHandler.default_exception_handler
    )


def handle_errors(func):
    """Decorator to handle errors in async functions."""
    import asyncio
    from functools import wraps

    @wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            if asyncio.iscoroutinefunction(func):
                return await func(*args, **kwargs)
            return func(*args, **kwargs)
        except APIError as e:
            logger.warning(
                f"{e.code}: {e.message}",
                extra={"details": e.details, "status_code": e.status_code},
            )
            raise HTTPException(status_code=e.status_code, detail=e.message)
        except Exception as e:
            logger.error(
                f"Unexpected error in {func.__name__}",
                exc_info=(type(e), e, e.__traceback__),
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="An unexpected error occurred",
            )

    return wrapper
