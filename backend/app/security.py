import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response

SESSION_COOKIE_NAME = "twiggy_session"

_ph = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _ph.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Constant-time Argon2 verification. Eval users have password_hash=None and always fail."""
    if not password_hash or not password:
        return False
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def generate_token() -> str:
    """Generate a cryptographically random opaque bearer/session token."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Store only the SHA-256 hex digest of tokens in MongoDB."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def set_session_cookie(
    response: Response,
    raw_token: str,
    *,
    max_age_seconds: int,
    secure: bool,
) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def clear_session_cookie(response: Response, *, secure: bool) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
