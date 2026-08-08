"""Domain exceptions.

Services raise these; the API layer never has to think about HTTP status codes,
and the handlers in `app/core/handlers.py` translate them into a single,
consistent error envelope.
"""

from typing import Any


class AppException(Exception):
    """Base class for every expected (i.e. non-bug) failure."""

    status_code: int = 500
    error_code: str = "internal_server_error"
    message: str = "An unexpected error occurred."

    headers: dict[str, str] | None = None

    def __init__(
        self,
        message: str | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.details = details
        self.headers = headers or self.__class__.headers
        super().__init__(self.message)


class NotFoundError(AppException):
    status_code = 404
    error_code = "not_found"
    message = "Resource not found."


class EmployeeNotFoundError(NotFoundError):
    error_code = "employee_not_found"

    def __init__(self, employee_id: int | str) -> None:
        super().__init__(f"Employee with id '{employee_id}' was not found.")


class ConflictError(AppException):
    status_code = 409
    error_code = "conflict"
    message = "Resource conflict."


class DuplicateEmployeeError(ConflictError):
    error_code = "duplicate_employee"

    def __init__(self, field: str, value: str) -> None:
        super().__init__(f"An employee with {field} '{value}' already exists.")


class BadRequestError(AppException):
    status_code = 400
    error_code = "bad_request"
    message = "The request could not be processed."


class InvalidSortFieldError(BadRequestError):
    error_code = "invalid_sort_field"

    def __init__(self, field: str, allowed: list[str]) -> None:
        super().__init__(
            f"Cannot sort by '{field}'.",
            details={"allowed_sort_fields": sorted(allowed)},
        )


class BusinessRuleViolationError(AppException):
    status_code = 422
    error_code = "business_rule_violation"
    message = "The request violates a business rule."


# --------------------------------------------------------------------------- #
#  Authentication & authorisation
# --------------------------------------------------------------------------- #
class AuthenticationError(AppException):
    """401 - we do not know who you are (or your proof expired)."""

    status_code = 401
    error_code = "not_authenticated"
    message = "Authentication credentials were missing or invalid."
    headers = {"WWW-Authenticate": "Bearer"}


class InvalidCredentialsError(AuthenticationError):
    error_code = "invalid_credentials"
    message = "Incorrect email or password."


class InvalidTokenError(AuthenticationError):
    error_code = "invalid_token"

    def __init__(self, reason: str | None = None) -> None:
        super().__init__("The token is invalid." + (f" ({reason})" if reason else ""))


class TokenExpiredError(AuthenticationError):
    error_code = "token_expired"
    message = "The token has expired. Use your refresh token to obtain a new one."


class TokenRevokedError(AuthenticationError):
    error_code = "token_revoked"
    message = "This refresh token has already been used or was revoked."


class InactiveUserError(AuthenticationError):
    status_code = 403
    error_code = "inactive_user"
    message = "This account has been deactivated."
    headers = None


class PermissionDeniedError(AppException):
    """403 - we know who you are; you are just not allowed to do this."""

    status_code = 403
    error_code = "permission_denied"
    message = "You do not have permission to perform this action."

    def __init__(self, required: list[str] | None = None) -> None:
        super().__init__(details={"required_roles": required} if required else None)


class DuplicateUserError(ConflictError):
    error_code = "duplicate_user"

    def __init__(self, email: str) -> None:
        super().__init__(f"A user with email '{email}' already exists.")
