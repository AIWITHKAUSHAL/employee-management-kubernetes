"""Auth request/response schemas."""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.user import Role
from app.schemas.employee import clean_name

# bcrypt hashes at most 72 bytes; anything longer is silently ignored by the
# algorithm, so we reject it rather than pretend the extra characters matter.
Password = Field(..., min_length=8, max_length=72, examples=["Str0ng!Passw0rd"])


def validate_password_strength(value: str) -> str:
    if len(value.encode("utf-8")) > 72:
        raise ValueError("password must be at most 72 bytes")
    checks = {
        "an uppercase letter": r"[A-Z]",
        "a lowercase letter": r"[a-z]",
        "a digit": r"\d",
        "a special character": r"[^A-Za-z0-9]",
    }
    missing = [label for label, pattern in checks.items() if not re.search(pattern, value)]
    if missing:
        raise ValueError("password must contain " + ", ".join(missing))
    return value


# ------------------------------------------------------------------ users ---
class UserCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    email: EmailStr = Field(..., description="Login identifier. Must be unique.")
    full_name: str = Field(..., min_length=2, max_length=120, examples=["Aarav Sharma"])
    password: str = Password

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return clean_name(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class AdminUserCreate(UserCreate):
    """Only an admin may choose the role at creation time."""

    role: Role = Field(default=Role.USER, description="Role to assign.")


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: Role
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UserRoleUpdate(BaseModel):
    role: Role = Field(..., description="New role for this user.")


class UserStatusUpdate(BaseModel):
    is_active: bool = Field(..., description="Set false to deactivate the account.")


class PasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Password

    @field_validator("new_password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


# ----------------------------------------------------------------- tokens ---
class TokenPair(BaseModel):
    """The OAuth2 password-flow response body."""

    access_token: str = Field(..., description="Short-lived JWT. Send as `Authorization: Bearer`.")
    refresh_token: str = Field(..., description="Long-lived token, used only at /auth/refresh.")
    token_type: str = Field(default="bearer", examples=["bearer"])
    expires_in: int = Field(..., description="Access-token lifetime in seconds.", examples=[900])


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., description="The refresh token issued at login.")


class LoginRequest(BaseModel):
    """JSON alternative to the OAuth2 form-encoded login."""

    email: EmailStr
    password: str = Field(..., min_length=1)


class TokenPayload(BaseModel):
    """Decoded JWT claims - useful for documentation and debugging."""

    sub: str
    type: str
    jti: str
    exp: int
    iat: int
    role: str | None = None
    email: str | None = None
