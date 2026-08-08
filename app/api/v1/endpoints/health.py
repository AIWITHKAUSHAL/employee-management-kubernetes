"""Liveness / readiness probes - used by Docker HEALTHCHECK and orchestrators."""

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import AppSettings, DbSession
from app.schemas.common import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
def health(settings: AppSettings) -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=settings.PROJECT_NAME,
        version=settings.VERSION,
        environment=settings.ENVIRONMENT,
        database="not checked",
    )


@router.get("/health/ready", response_model=HealthResponse, summary="Readiness probe")
def readiness(session: DbSession, settings: AppSettings) -> HealthResponse:
    try:
        session.execute(text("SELECT 1"))
        db_state = "reachable"
        status_text = "ok"
    except Exception:  # pragma: no cover - exercised only when the DB is down
        db_state = "unreachable"
        status_text = "degraded"
    return HealthResponse(
        status=status_text,
        service=settings.PROJECT_NAME,
        version=settings.VERSION,
        environment=settings.ENVIRONMENT,
        database=db_state,
    )
