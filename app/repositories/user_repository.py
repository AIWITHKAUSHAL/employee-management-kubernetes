"""Data access for users and refresh tokens."""

from datetime import UTC, datetime

from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.user import RefreshToken, User


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------- users ---
    def get_by_id(self, user_id: int) -> User | None:
        return self.session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.lower())
        return self.session.scalars(stmt).first()

    def list_paginated(
        self, *, page: int, size: int, search: str | None = None, role: str | None = None
    ) -> tuple[list[User], int]:
        stmt: Select[tuple[User]] = select(User)
        if search:
            pattern = f"%{search.lower()}%"
            stmt = stmt.where(
                or_(func.lower(User.email).like(pattern), func.lower(User.full_name).like(pattern))
            )
        if role:
            stmt = stmt.where(User.role == role)

        total = self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        stmt = stmt.order_by(User.id).offset((page - 1) * size).limit(size)
        return list(self.session.scalars(stmt).all()), total

    def create(self, user: User) -> User:
        self.session.add(user)
        self.session.commit()
        self.session.refresh(user)
        return user

    def save(self, user: User) -> User:
        self.session.commit()
        self.session.refresh(user)
        return user

    def count(self) -> int:
        return self.session.scalar(select(func.count()).select_from(User)) or 0

    # ---------------------------------------------------- refresh tokens ---
    def store_refresh_token(
        self, *, jti: str, token_hash: str, user_id: int, expires_at: datetime
    ) -> RefreshToken:
        token = RefreshToken(
            jti=jti, token_hash=token_hash, user_id=user_id, expires_at=expires_at
        )
        self.session.add(token)
        self.session.commit()
        return token

    def get_refresh_token(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return self.session.scalars(stmt).first()

    def revoke_refresh_token(self, token: RefreshToken) -> None:
        token.revoked_at = datetime.now(UTC).replace(tzinfo=None)
        self.session.commit()

    def revoke_all_for_user(self, user_id: int) -> int:
        """Used on logout-everywhere, password change, and refresh-token reuse."""
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC).replace(tzinfo=None))
        )
        result = self.session.execute(stmt)
        self.session.commit()
        return int(result.rowcount or 0)

    def purge_expired_tokens(self) -> int:
        """Housekeeping - safe to run from a cron job or on startup."""
        from sqlalchemy import delete

        cutoff = datetime.now(UTC).replace(tzinfo=None)
        result = self.session.execute(delete(RefreshToken).where(RefreshToken.expires_at < cutoff))
        self.session.commit()
        return int(result.rowcount or 0)
