"""Global exception handlers - every error leaves the API in the same shape."""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppException
from app.core.logging_config import get_logger, request_id_ctx

logger = get_logger(__name__)


def _envelope(
    status_code: int,
    error_code: str,
    message: str,
    details: object | None = None,
    path: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, object] = {
        "success": False,
        "error": {
            "code": error_code,
            "message": message,
        },
        "request_id": request_id_ctx.get(),
    }
    if details is not None:
        body["error"]["details"] = details  # type: ignore[index]
    if path:
        body["path"] = path
    return JSONResponse(status_code=status_code, content=body, headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach handlers, ordered from most specific to most generic."""

    @app.exception_handler(AppException)
    async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
        logger.warning(
            "Domain error: %s", exc.message,
            extra={"ctx_error_code": exc.error_code, "ctx_path": request.url.path},
        )
        return _envelope(
            exc.status_code,
            exc.error_code,
            exc.message,
            exc.details,
            request.url.path,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Pydantic validation errors -> 422 with a flat, readable field list."""
        details = [
            {
                "field": ".".join(str(part) for part in err["loc"][1:]) or str(err["loc"][0]),
                "message": err["msg"],
                "type": err["type"],
            }
            for err in exc.errors()
        ]
        logger.info("Validation failed for %s", request.url.path, extra={"ctx_errors": details})
        return _envelope(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "validation_error",
            "One or more fields failed validation.",
            details,
            request.url.path,
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
        logger.error("Database integrity error", exc_info=exc)
        return _envelope(
            status.HTTP_409_CONFLICT,
            "integrity_error",
            "The operation conflicts with existing data.",
            path=request.url.path,
        )

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error("Database error", exc_info=exc)
        return _envelope(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "database_error",
            "The database is currently unavailable.",
            path=request.url.path,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _envelope(
            exc.status_code,
            f"http_{exc.status_code}",
            str(exc.detail),
            path=request.url.path,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Last line of defence - never leak a stack trace to the client."""
        logger.exception("Unhandled exception on %s", request.url.path)
        return _envelope(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_server_error",
            "An unexpected error occurred. Please contact support with the request id.",
            path=request.url.path,
        )
