"""Authentication business logic.

Everything security-relevant that is *not* a pure crypto primitive lives here:
registration rules, login, token issuance, rotation and revocation.
"""

from datetime import UTC, datetime

from app.core.config import settings
from app.core.exceptions import (
    DuplicateUserError,
    InactiveUserError,
    InvalidCredentialsError,
    InvalidTokenError,
    NotFoundError,
    PermissionDeniedError,
    TokenRevokedError,
)
from app.core.logging_config import get_logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    fake_verify,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)
from app.models.user import Role, User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import AdminUserCreate, TokenPair, UserCreate, UserRead

logger = get_logger(__name__)


class AuthService:
    def __init__(self, repository: UserRepository) -> None:
        self.repository = repository

    # -------------------------------------------------------- registration ---
    def register(self, payload: UserCreate, role: Role = Role.USER) -> UserRead:
        if self.repository.get_by_email(payload.email):
            raise DuplicateUserError(payload.email)

        # An admin-created payload may carry its own role; self-registration may not.
        assigned_role = getattr(payload, "role", None) if isinstance(payload, AdminUserCreate) else None
        user = User(
            email=payload.email,
            full_name=payload.full_name,
            hashed_password=hash_password(payload.password),
            role=(assigned_role or role).value if hasattr(assigned_role or role, "value") else str(assigned_role or role),
            is_active=True,
        )
        created = self.repository.create(user)
        logger.info("User registered", extra={"ctx_user_id": created.id, "ctx_role": created.role})
        return UserRead.model_validate(created)

    # --------------------------------------------------------------- login ---
    def authenticate(self, email: str, password: str) -> User:
        user = self.repository.get_by_email(email)

        if user is None:
            # Same work, same timing, same error message as a wrong password -
            # the response must not reveal whether the account exists.
            fake_verify()
            raise InvalidCredentialsError()

        if not verify_password(password, user.hashed_password):
            logger.warning("Failed login attempt", extra={"ctx_user_id": user.id})
            raise InvalidCredentialsError()

        if not user.is_active:
            raise InactiveUserError()

        # Transparently upgrade hashes when the cost factor policy increases.
        if needs_rehash(user.hashed_password):
            user.hashed_password = hash_password(password)

        user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
        self.repository.save(user)
        return user

    def login(self, email: str, password: str) -> TokenPair:
        user = self.authenticate(email, password)
        return self._issue_token_pair(user)

    # ------------------------------------------------------------- refresh ---
    def refresh(self, refresh_token: str) -> TokenPair:
        """Rotating refresh with reuse detection.

        Every refresh burns the presented token and issues a new one. If a token
        that was already burned comes back, it means it leaked - so we revoke the
        user's whole token family and force a fresh login.
        """
        payload = decode_token(refresh_token, expected_type="refresh")
        stored = self.repository.get_refresh_token(hash_token(refresh_token))

        if stored is None:
            # Correctly signed but unknown to us: already purged, or forged with a
            # leaked key. Either way, do not honour it.
            raise InvalidTokenError("token is not recognised")

        if stored.is_revoked:
            logger.error(
                "Refresh token reuse detected - revoking all sessions",
                extra={"ctx_user_id": stored.user_id, "ctx_jti": stored.jti},
            )
            self.repository.revoke_all_for_user(stored.user_id)
            raise TokenRevokedError()

        user = self.repository.get_by_id(int(payload["sub"]))
        if user is None:
            raise InvalidTokenError("user no longer exists")
        if not user.is_active:
            raise InactiveUserError()

        self.repository.revoke_refresh_token(stored)   # rotate
        return self._issue_token_pair(user)

    # -------------------------------------------------------------- logout ---
    def logout(self, refresh_token: str) -> None:
        stored = self.repository.get_refresh_token(hash_token(refresh_token))
        if stored and not stored.is_revoked:
            self.repository.revoke_refresh_token(stored)
            logger.info("User logged out", extra={"ctx_user_id": stored.user_id})

    def logout_everywhere(self, user_id: int) -> int:
        revoked = self.repository.revoke_all_for_user(user_id)
        logger.info("All sessions revoked", extra={"ctx_user_id": user_id, "ctx_count": revoked})
        return revoked

    # ------------------------------------------------------------ password ---
    def change_password(self, user: User, current_password: str, new_password: str) -> None:
        if not verify_password(current_password, user.hashed_password):
            raise InvalidCredentialsError("Your current password is incorrect.")
        user.hashed_password = hash_password(new_password)
        self.repository.save(user)
        # A password change must invalidate every existing session.
        self.repository.revoke_all_for_user(user.id)
        logger.info("Password changed", extra={"ctx_user_id": user.id})

    # ----------------------------------------------------- admin functions ---
    def set_role(self, actor: User, user_id: int, role: Role) -> UserRead:
        user = self._get_user_or_404(user_id)
        if actor.id == user.id and role != Role.ADMIN:
            # Stops the last admin locking everyone out of the admin surface.
            raise PermissionDeniedError()
        user.role = role.value
        self.repository.save(user)
        self.repository.revoke_all_for_user(user.id)  # old tokens carry the old role
        logger.info("Role changed", extra={"ctx_user_id": user.id, "ctx_role": role.value})
        return UserRead.model_validate(user)

    def set_active(self, actor: User, user_id: int, is_active: bool) -> UserRead:
        user = self._get_user_or_404(user_id)
        if actor.id == user.id and not is_active:
            raise PermissionDeniedError()
        user.is_active = is_active
        self.repository.save(user)
        if not is_active:
            self.repository.revoke_all_for_user(user.id)
        return UserRead.model_validate(user)

    def _get_user_or_404(self, user_id: int) -> User:
        user = self.repository.get_by_id(user_id)
        if user is None:
            raise NotFoundError(f"User with id '{user_id}' was not found.")
        return user

    # ------------------------------------------------------------ internal ---
    def _issue_token_pair(self, user: User) -> TokenPair:
        access_token, _ = create_access_token(user.id, user.role, user.email)
        refresh_token, jti, expires_at = create_refresh_token(user.id)

        self.repository.store_refresh_token(
            jti=jti,
            token_hash=hash_token(refresh_token),
            user_id=user.id,
            expires_at=expires_at.replace(tzinfo=None),
        )
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
