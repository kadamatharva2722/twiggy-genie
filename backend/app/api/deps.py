import ipaddress

from fastapi import Depends, Request
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings
from app.db import get_db
from app.errors import AppError, ErrorCode
from app.models.auth import UserResponse
from app.security import SESSION_COOKIE_NAME
from app.services import auth_service


def get_client_ip(request: Request) -> str:
    """Return real client IP without trusting spoofable X-Forwarded-For entries.

    When TRUSTED_PROXY_HOPS == 0, X-Forwarded-For is ignored completely.
    When TRUSTED_PROXY_HOPS == N (> 0), selects the Nth entry from the right
    (appended by the trusted proxy chain), never the leftmost client-supplied IP.
    """
    fallback = request.client.host if request.client and request.client.host else "unknown"
    hops = get_settings().TRUSTED_PROXY_HOPS
    if hops <= 0:
        return fallback

    xff = request.headers.get("x-forwarded-for", "")
    if not xff:
        return fallback
    parts = [p.strip() for p in xff.split(",") if p.strip()]
    if len(parts) < hops:
        return fallback

    candidate = parts[-hops]
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return fallback
    return candidate


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def get_session_cookie_token(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE_NAME)


async def get_current_cookie_user(
    request: Request,
    db: AsyncDatabase = Depends(get_db),
) -> UserResponse:
    raw = get_session_cookie_token(request)
    if not raw:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Authentication required.", 401)
    return await auth_service.resolve_user_from_token(db, raw, allowed_kinds=("session",))


async def get_current_bearer_user(
    request: Request,
    db: AsyncDatabase = Depends(get_db),
) -> UserResponse:
    raw = _extract_bearer_token(request)
    if not raw:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Bearer token required.", 401)
    return await auth_service.resolve_user_from_token(db, raw, allowed_kinds=("mcp", "eval"))


async def get_current_user(
    request: Request,
    db: AsyncDatabase = Depends(get_db),
) -> UserResponse:
    """Resolve user strictly from verified Bearer token or session cookie (Rule A3)."""
    bearer = _extract_bearer_token(request)
    if bearer is not None:
        return await auth_service.resolve_user_from_token(db, bearer, allowed_kinds=("mcp", "eval"))
    cookie = get_session_cookie_token(request)
    if cookie:
        return await auth_service.resolve_user_from_token(db, cookie, allowed_kinds=("session",))
    raise AppError(ErrorCode.UNAUTHENTICATED, "Authentication required.", 401)
