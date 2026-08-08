"""Middleware: correlation id + access logging + response timing."""

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging_config import get_logger, request_id_ctx

logger = get_logger("app.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Tags every request with an id so logs and error bodies can be correlated."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_ctx.set(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()

        try:
            try:
                response = await call_next(request)
            except Exception:
                elapsed = (time.perf_counter() - started) * 1000
                logger.exception(
                    "%s %s failed after %.2fms", request.method, request.url.path, elapsed
                )
                raise

            elapsed = (time.perf_counter() - started) * 1000
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Process-Time-ms"] = f"{elapsed:.2f}"

            logger.info(
                "%s %s -> %s (%.2fms)",
                request.method,
                request.url.path,
                response.status_code,
                elapsed,
                extra={
                    "ctx_method": request.method,
                    "ctx_path": request.url.path,
                    "ctx_status": response.status_code,
                    "ctx_duration_ms": round(elapsed, 2),
                    "ctx_client": request.client.host if request.client else None,
                },
            )
            return response
        finally:
            # Reset only after logging, so the access log carries the id too.
            request_id_ctx.reset(token)
