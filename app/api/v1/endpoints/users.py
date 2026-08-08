"""Admin-only user administration."""

from fastapi import APIRouter, Path, Query, status

from app.api.deps import AdminOnly, AdminUser, AuthServiceDep, Pagination
from app.models.user import Role
from app.schemas.auth import AdminUserCreate, UserRead, UserRoleUpdate, UserStatusUpdate
from app.schemas.common import ErrorResponse, Page

router = APIRouter(
    prefix="/users",
    tags=["Users (admin)"],
    dependencies=[AdminOnly],  # <- every route below is admin-gated in one line
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Admin role required"},
    },
)

UserId = Path(..., gt=0, description="Primary key of the user.")


@router.get("", response_model=Page[UserRead], summary="List accounts")
def list_users(
    service: AuthServiceDep,
    pagination: Pagination,
    search: str | None = Query(None, min_length=1, description="Match email or name."),
    role: Role | None = Query(None, description="Filter by role."),
) -> Page[UserRead]:
    users, total = service.repository.list_paginated(
        page=pagination.page,
        size=pagination.size,
        search=search,
        role=role.value if role else None,
    )
    return Page.create(
        items=[UserRead.model_validate(u) for u in users],
        total=total,
        page=pagination.page,
        size=pagination.size,
    )


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account with an explicit role",
    responses={409: {"model": ErrorResponse, "description": "Email already registered"}},
)
def create_user(payload: AdminUserCreate, service: AuthServiceDep) -> UserRead:
    return service.register(payload)


@router.patch(
    "/{user_id}/role",
    response_model=UserRead,
    summary="Change a user's role",
    description=(
        "Promotes or demotes an account. All of that user's sessions are revoked, "
        "because their existing access tokens still carry the old role claim.\n\n"
        "An admin cannot demote themselves."
    ),
    responses={404: {"model": ErrorResponse, "description": "User not found"}},
)
def change_role(
    payload: UserRoleUpdate,
    admin: AdminUser,
    service: AuthServiceDep,
    user_id: int = UserId,
) -> UserRead:
    return service.set_role(admin, user_id, payload.role)


@router.patch(
    "/{user_id}/status",
    response_model=UserRead,
    summary="Activate or deactivate an account",
    description="Deactivating revokes every session immediately. An admin cannot deactivate themselves.",
    responses={404: {"model": ErrorResponse, "description": "User not found"}},
)
def change_status(
    payload: UserStatusUpdate,
    admin: AdminUser,
    service: AuthServiceDep,
    user_id: int = UserId,
) -> UserRead:
    return service.set_active(admin, user_id, payload.is_active)
