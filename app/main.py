"""Application factory - wiring, middleware, docs and lifespan live here."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.handlers import register_exception_handlers
from app.core.logging_config import get_logger, setup_logging
from app.db.database import create_tables
from app.middleware.request_context import RequestContextMiddleware

setup_logging(level=settings.LOG_LEVEL, json_logs=settings.LOG_JSON)
logger = get_logger(__name__)

TAGS_METADATA = [
    {
        "name": "Employees",
        "description": (
            "Create, read, update and delete employees, plus **search**, **filtering**, "
            "**sorting** and **pagination** on the list endpoint."
        ),
    },
    {
        "name": "Authentication",
        "description": (
            "Register, log in (**OAuth2 password flow**), rotate refresh tokens and manage "
            "your own account. Use the **Authorize** button above to log in once and have "
            "every 'Try it out' call below carry your token."
        ),
    },
    {
        "name": "Users (admin)",
        "description": "Account administration. Every route requires the **admin** role.",
    },
    {"name": "Health", "description": "Liveness and readiness probes for containers and load balancers."},
]

DESCRIPTION = """
A production-style **Employee Management REST API**.

### What it demonstrates
* **JWT authentication** - OAuth2 password flow, bcrypt hashing, rotating refresh tokens
* **Role-based access** - reads for any signed-in user, writes for admins
* Layered architecture - router -> service -> repository -> database
* `APIRouter` with versioned prefixes (`/api/v1`)
* Dependency injection for the DB session, repository, service and query params
* Pydantic v2 request validation and typed `response_model`s
* One consistent error envelope for every failure, via global exception handlers
* JSON logging with a per-request correlation id (`X-Request-ID`)

### Getting started
1. Click **Authorize** and log in (dev bootstrap: `admin@example.com` / `Admin@12345`)
2. Everything below is now authenticated

### Quick tour
1. `POST /api/v1/employees` - create (admin only)
2. `GET  /api/v1/employees?q=aarav&department=Engineering&sort_by=salary&sort_order=desc&page=1&size=10`
3. `PATCH /api/v1/employees/{id}` - partial update
4. `DELETE /api/v1/employees/{id}` - remove
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start-up / shut-down hooks (replaces the deprecated @on_event)."""
    logger.info("Starting %s v%s (%s)", settings.PROJECT_NAME, settings.VERSION, settings.ENVIRONMENT)
    create_tables()
    if settings.is_production and "CHANGE-ME" in settings.SECRET_KEY:  # pragma: no cover
        raise RuntimeError("Refusing to start in production with the default SECRET_KEY.")
    if settings.SEED_ON_STARTUP:
        from app.db.seed import seed_admin_user, seed_employees

        seed_admin_user()
        seed_employees()
    yield
    logger.info("Shutting down %s", settings.PROJECT_NAME)


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.PROJECT_NAME,
        description=DESCRIPTION,
        version=settings.VERSION,
        openapi_tags=TAGS_METADATA,
        docs_url=settings.DOCS_URL,
        redoc_url=settings.REDOC_URL,
        openapi_url=settings.OPENAPI_URL,
        contact={"name": "Tech With Kaushal", "url": "https://www.youtube.com/@TechWithKaushal"},
        license_info={"name": "MIT", "url": "https://opensource.org/licenses/MIT"},
        lifespan=lifespan,
    )

    # Middleware is LIFO: the one added last runs first.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Process-Time-ms"],
    )
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url=settings.DOCS_URL)

    return app


app = create_app()
