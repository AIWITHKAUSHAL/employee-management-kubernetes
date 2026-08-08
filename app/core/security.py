"""Cryptographic primitives: password hashing and JWT encode/decode.

Nothing in here touches the database or FastAPI - it is pure, and therefore
trivially unit-testable.
"""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import bcrypt
import jwt

from app.core.config import settings
from app.core.exceptions import InvalidTokenError, TokenExpiredError

TokenType = Literal["access", "refresh"]

# A pre-computed hash used to burn the same CPU time when a login is attempted
# against an email that does not exist. Without it, response timing tells an
# attacker which emails are registered.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt(rounds=12)).decode()

# bcrypt silently truncates anything past 72 bytes; we reject instead of truncating.
BCRYPT_MAX_BYTES = 72


# --------------------------------------------------------------- passwords ---
def hash_password(password: str) -> str:
    """Hash with bcrypt. The salt is generated per-password and stored in the digest."""
    encoded = password.encode("utf-8")
    if len(encoded) > BCRYPT_MAX_BYTES:
        raise ValueError(f"password must be at most {BCRYPT_MAX_BYTES} bytes")
    return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Constant-time verification. Returns False rather than raising on a bad digest."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def fake_verify() -> None:
    """Burn equivalent CPU when the user does not exist (anti user-enumeration)."""
    bcrypt.checkpw(b"dummy-password-for-timing", _DUMMY_HASH.encode("utf-8"))


def needs_rehash(hashed_password: str) -> bool:
    """True when a stored hash uses fewer rounds than the current policy."""
    try:
        rounds = int(hashed_password.split("$")[2])
    except (IndexError, ValueError):
        return True
    return rounds < settings.BCRYPT_ROUNDS


# -------------------------------------------------------------------- JWT ---
def _create_token(
    subject: str,
    token_type: TokenType,
    expires_delta: timedelta,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Return (encoded_token, jti, expires_at)."""
    now = datetime.now(UTC)
    expires_at = now + expires_delta
    jti = str(uuid.uuid4())

    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,   # <- stops an access token being replayed at /refresh
        "jti": jti,
        "iat": now,
        "nbf": now,
        "exp": expires_at,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
    }
    if extra_claims:
        payload.update(extra_claims)

    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, expires_at


def create_access_token(user_id: int, role: str, email: str) -> tuple[str, datetime]:
    token, _, expires_at = _create_token(
        subject=str(user_id),
        token_type="access",
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        extra_claims={"role": role, "email": email},
    )
    return token, expires_at


def create_refresh_token(user_id: int) -> tuple[str, str, datetime]:
    """Refresh tokens carry no role/email - they are opaque bearer credentials."""
    return _create_token(
        subject=str(user_id),
        token_type="refresh",
        expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    """Verify signature, expiry, issuer, audience *and* token type."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "jti", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError() from exc
    except jwt.InvalidTokenError as exc:
        raise InvalidTokenError(str(exc)) from exc

    if payload.get("type") != expected_type:
        raise InvalidTokenError(f"expected a {expected_type} token")
    return payload


def hash_token(token: str) -> str:
    """Refresh tokens are stored as SHA-256 digests, never in plaintext.

    bcrypt is unnecessary here: the token is already 200+ bits of entropy, so
    there is nothing to brute-force and we want the lookup to stay fast.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
