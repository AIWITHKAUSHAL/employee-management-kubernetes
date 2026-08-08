"""Authentication routes: OAuth2 password flow, refresh, logout, profile."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import ActiveUser, AuthServiceDep, CurrentUser
from app.schemas.auth import (
    LoginRequest,
    PasswordChange,
    RefreshRequest,
    TokenPair,
    UserCreate,
    UserRead,
)
from app.schemas.common import ErrorResponse, MessageResponse

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new account",
    description=(
        "Creates a **user**-role account. Roles cannot be self-assigned - only an "
        "admin can promote an account via `PATCH /users/{id}/role`.\n\n"
        "Password rules: at least 8 characters (max 72 bytes), with an uppercase "
        "letter, a lowercase letter, a digit and a special character."
    ),
    responses={409: {"model": ErrorResponse, "description": "Email already registered"}},
)
def register(payload: UserCreate, service: AuthServiceDep) -> UserRead:
    return service.register(payload)


@router.post(
    "/login",
    response_model=TokenPair,
    summary="Log in (OAuth2 password flow)",
    description=(
        "The **OAuth2 password flow** endpoint. Send `application/x-www-form-urlencoded` "
        "with `username` and `password` - `username` is your email address.\n\n"
        "This is the URL wired into Swagger's **Authorize** button, so logging in there "
        "authenticates every subsequent 'Try it out' call.\n\n"
        "Returns a short-lived access token and a long-lived refresh token."
    ),
    responses={401: {"model": ErrorResponse, "description": "Incorrect email or password"}},
)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    service: AuthServiceDep,
) -> TokenPair:
    return service.login(form_data.username, form_data.password)


@router.post(
    "/login/json",
    response_model=TokenPair,
    summary="Log in (JSON body)",
    description="Same as `/auth/login` but accepts JSON - convenient for SPA and mobile clients.",
    responses={401: {"model": ErrorResponse, "description": "Incorrect email or password"}},
)
def login_json(payload: LoginRequest, service: AuthServiceDep) -> TokenPair:
    return service.login(payload.email, payload.password)


@router.post(
    "/refresh",
    response_model=TokenPair,
    summary="Exchange a refresh token for a new token pair",
    description=(
        "**Rotating refresh with reuse detection.** Every call burns the token you "
        "present and returns a brand-new pair.\n\n"
        "If a token that was already used comes back, we treat it as a leak: every "
        "session for that user is revoked and the caller must log in again."
    ),
    responses={401: {"model": ErrorResponse, "description": "Invalid, expired or reused token"}},
)
def refresh(payload: RefreshRequest, service: AuthServiceDep) -> TokenPair:
    return service.refresh(payload.refresh_token)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Log out of this session",
    description=(
        "Revokes the supplied refresh token. The access token stays valid until it expires."
    ),
)
def logout(payload: RefreshRequest, service: AuthServiceDep) -> MessageResponse:
    service.logout(payload.refresh_token)
    return MessageResponse(message="Logged out.")


@router.post(
    "/logout-all",
    response_model=MessageResponse,
    summary="Log out of every device",
    responses={401: {"model": ErrorResponse, "description": "Not authenticated"}},
)
def logout_all(user: ActiveUser, service: AuthServiceDep) -> MessageResponse:
    count = service.logout_everywhere(user.id)
    return MessageResponse(message=f"Revoked {count} active session(s).")


@router.get(
    "/me",
    response_model=UserRead,
    summary="Who am I?",
    description="Returns the account attached to the bearer token. A quick way to verify a login.",
    responses={401: {"model": ErrorResponse, "description": "Not authenticated"}},
)
def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.post(
    "/change-password",
    response_model=MessageResponse,
    summary="Change your password",
    description="Requires the current password. **All existing sessions are revoked** on success.",
    responses={401: {"model": ErrorResponse, "description": "Current password incorrect"}},
)
def change_password(
    payload: PasswordChange, user: ActiveUser, service: AuthServiceDep
) -> MessageResponse:
    service.change_password(user, payload.current_password, payload.new_password)
    return MessageResponse(message="Password updated. Please log in again.")
