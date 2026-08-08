"""Dependency injection wiring.

Every router receives ready-made objects instead of building them itself:
    request -> get_db -> get_employee_repository -> get_employee_service -> route
Swapping the database (e.g. in tests) is a one-line dependency_overrides call.
"""

from collections.abc import Generator
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings, settings
from app.db.database import SessionLocal
from app.models.employee import Department, EmploymentStatus
from app.repositories.employee_repository import SORTABLE_FIELDS, EmployeeRepository
from app.services.employee_service import EmployeeService


# --------------------------------------------------------------- database ---
def get_db() -> Generator[Session, None, None]:
    """One session per request, always closed, rolled back on failure."""
    session = SessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


# ------------------------------------------------------------ repo/service ---
def get_employee_repository(session: DbSession) -> EmployeeRepository:
    return EmployeeRepository(session)


def get_employee_service(
    repository: Annotated[EmployeeRepository, Depends(get_employee_repository)],
) -> EmployeeService:
    return EmployeeService(repository)


EmployeeServiceDep = Annotated[EmployeeService, Depends(get_employee_service)]


# ------------------------------------------------------------- query params ---
@dataclass(slots=True)
class PaginationParams:
    """Reusable ?page= & ?size= pair, validated and documented in Swagger."""

    page: int = Query(1, ge=1, description="Page number, starting at 1.")
    size: int = Query(
        settings.DEFAULT_PAGE_SIZE,
        ge=1,
        le=settings.MAX_PAGE_SIZE,
        description=f"Items per page (max {settings.MAX_PAGE_SIZE}).",
    )


@dataclass(slots=True)
class SortParams:
    """Reusable ?sort_by= & ?sort_order= pair."""

    sort_by: str = Query(
        "id",
        description="Field to sort by. Allowed: " + ", ".join(sorted(SORTABLE_FIELDS)),
        examples=["salary"],
    )
    sort_order: str = Query(
        "asc", pattern="^(asc|desc)$", description="Sort direction: asc or desc."
    )


@dataclass(slots=True)
class EmployeeFilterParams:
    """Every optional filter the list endpoint understands."""

    search: str | None = Query(
        None,
        min_length=1,
        max_length=100,
        alias="q",
        description="Free-text search across name, email, designation and code.",
        examples=["aarav"],
    )
    department: Department | None = Query(None, description="Exact department match.")
    status: EmploymentStatus | None = Query(None, description="Exact employment status match.")
    designation: str | None = Query(None, min_length=1, description="Partial designation match.")
    min_salary: float | None = Query(None, ge=0, description="Lower salary bound (inclusive).")
    max_salary: float | None = Query(None, ge=0, description="Upper salary bound (inclusive).")
    joined_after: date | None = Query(None, description="Joined on or after this date.")
    joined_before: date | None = Query(None, description="Joined on or before this date.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "search": self.search,
            "department": self.department.value if self.department else None,
            "status": self.status.value if self.status else None,
            "designation": self.designation,
            "min_salary": self.min_salary,
            "max_salary": self.max_salary,
            "joined_after": self.joined_after,
            "joined_before": self.joined_before,
        }


Pagination = Annotated[PaginationParams, Depends()]
Sorting = Annotated[SortParams, Depends()]
Filters = Annotated[EmployeeFilterParams, Depends()]


# --------------------------------------------------------------------------- #
#  Authentication & authorisation dependencies
# --------------------------------------------------------------------------- #
from fastapi.security import OAuth2PasswordBearer  # noqa: E402

from app.core.exceptions import (  # noqa: E402
    AuthenticationError,
    InactiveUserError,
    InvalidTokenError,
    PermissionDeniedError,
)
from app.core.security import decode_token  # noqa: E402
from app.models.user import Role, User  # noqa: E402
from app.repositories.user_repository import UserRepository  # noqa: E402
from app.services.auth_service import AuthService  # noqa: E402

# `tokenUrl` is what puts the Authorize button into Swagger UI and tells it
# where to POST the username/password form. auto_error=False lets us raise our
# own envelope-shaped 401 instead of FastAPI's bare {"detail": ...}.
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_PREFIX}/auth/login",
    scheme_name="OAuth2PasswordBearer",
    description="Log in at `/auth/login` and paste the returned `access_token`.",
    auto_error=False,
)


def get_user_repository(session: DbSession) -> UserRepository:
    return UserRepository(session)


def get_auth_service(
    repository: Annotated[UserRepository, Depends(get_user_repository)],
) -> AuthService:
    return AuthService(repository)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_current_user(
    repository: Annotated[UserRepository, Depends(get_user_repository)],
    token: Annotated[str | None, Depends(oauth2_scheme)] = None,
) -> User:
    """Resolve the bearer token into a User, or raise 401.

    This is the single choke point for authentication: every protected route
    depends on it, directly or transitively.
    """
    if not token:
        raise AuthenticationError()

    payload = decode_token(token, expected_type="access")

    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidTokenError("subject claim is malformed") from exc

    user = repository.get_by_id(user_id)
    if user is None:
        # Token is valid but the account is gone - deleted since it was issued.
        raise InvalidTokenError("user no longer exists")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_active_user(user: CurrentUser) -> User:
    if not user.is_active:
        raise InactiveUserError()
    return user


ActiveUser = Annotated[User, Depends(get_current_active_user)]


class RoleChecker:
    """Callable dependency that gates a route on the caller's role.

    Used as `dependencies=[Depends(RoleChecker(Role.ADMIN))]` or as a parameter
    when the handler also needs the user object.
    """

    def __init__(self, *allowed_roles: Role) -> None:
        self.allowed_roles = {role.value for role in allowed_roles}

    def __call__(self, user: ActiveUser) -> User:
        if user.role not in self.allowed_roles:
            raise PermissionDeniedError(required=sorted(self.allowed_roles))
        return user


require_admin = RoleChecker(Role.ADMIN)
require_user = RoleChecker(Role.ADMIN, Role.USER)

AdminUser = Annotated[User, Depends(require_admin)]

# Ready-made dependency markers for `dependencies=[...]` on routes/routers.
AdminOnly = Depends(require_admin)
Authenticated = Depends(get_current_active_user)
