from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.models.auth import (
    CreateTokenRequest,
    EvalTokenRequest,
    LoginRequest,
    SignupRequest,
    TokenInfo,
    UserResponse,
)
from app.repos import cities as cities_repo
from app.repos import tokens as tokens_repo
from app.repos import users as users_repo
from app.security import generate_token, hash_password, hash_token, verify_password


def to_user_response(doc: dict[str, Any]) -> UserResponse:
    return UserResponse(
        id=doc["_id"],
        email=doc["email"],
        name=doc["name"],
        city=doc["city"],
        address=doc["address"],
        lat=doc["lat"],
        lng=doc["lng"],
        diet=doc["diet"],
        allergens=doc["allergens"],
        budget=doc["budget"],
        is_eval=doc["is_eval"],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


def to_token_info(doc: dict[str, Any]) -> TokenInfo:
    return TokenInfo(
        id=doc["_id"],
        label=doc["label"],
        kind=doc["kind"],
        created_at=doc["created_at"],
        expires_at=doc["expires_at"],
        revoked_at=doc.get("revoked_at"),
    )


async def _get_city_coords(db: AsyncDatabase, city: str) -> tuple[float, float]:
    centre = await cities_repo.get_city_centre(db, city)
    if centre is None:
        raise AppError(
            ErrorCode.INVALID_INPUT,
            f"City centre not available for {city}. Ensure database is seeded.",
            status_code=422,
        )
    return float(centre["lat"]), float(centre["lng"])


async def _issue_token(
    db: AsyncDatabase,
    *,
    user_id: str,
    kind: str,
    label: str,
    ttl: timedelta,
) -> tuple[str, dict[str, Any]]:
    now = datetime.now(timezone.utc)
    raw = generate_token()
    doc = {
        "_id": f"tok_{uuid4().hex}",
        "user_id": user_id,
        "token_hash": hash_token(raw),
        "kind": kind,
        "label": label,
        "created_at": now,
        "expires_at": now + ttl,
        "revoked_at": None,
        "last_used_at": None,
    }
    await tokens_repo.insert_token(db, doc)
    return raw, doc


async def signup(db: AsyncDatabase, req: SignupRequest) -> tuple[UserResponse, str, int]:
    settings = get_settings()
    lat, lng = await _get_city_coords(db, req.city)
    now = datetime.now(timezone.utc)
    user_doc = {
        "_id": f"u_{uuid4().hex}",
        "email": req.email,
        "name": req.name,
        "password_hash": hash_password(req.password),
        "city": req.city,
        "address": req.address or f"City Centre, {req.city}",
        "lat": lat,
        "lng": lng,
        "diet": req.diet,
        "allergens": req.allergens,
        "budget": req.budget,
        "is_eval": False,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await users_repo.insert_user(db, user_doc)
    except DuplicateKeyError:
        raise AppError(ErrorCode.CONFLICT, "An account with this email already exists.", 409)

    ttl = timedelta(hours=settings.SESSION_TTL_HOURS)
    raw_token, _ = await _issue_token(
        db,
        user_id=user_doc["_id"],
        kind="session",
        label="Web session",
        ttl=ttl,
    )
    return to_user_response(user_doc), raw_token, int(ttl.total_seconds())


async def login(db: AsyncDatabase, req: LoginRequest) -> tuple[UserResponse, str, int]:
    settings = get_settings()
    user_doc = await users_repo.get_user_by_email(db, req.email)
    # Eval users have is_eval=True and password_hash=None — they can never log in with a password.
    if (
        user_doc is None
        or user_doc.get("is_eval") is True
        or not verify_password(user_doc.get("password_hash"), req.password)
    ):
        raise AppError(ErrorCode.UNAUTHENTICATED, "Invalid email or password.", 401)

    ttl = timedelta(hours=settings.SESSION_TTL_HOURS)
    raw_token, _ = await _issue_token(
        db,
        user_id=user_doc["_id"],
        kind="session",
        label="Web session",
        ttl=ttl,
    )
    return to_user_response(user_doc), raw_token, int(ttl.total_seconds())


async def logout(db: AsyncDatabase, user_id: str, raw_session_token: str | None) -> None:
    if raw_session_token:
        await tokens_repo.revoke_token_by_hash(db, user_id, hash_token(raw_session_token))


async def create_mcp_token(
    db: AsyncDatabase,
    user_id: str,
    req: CreateTokenRequest,
) -> tuple[str, TokenInfo]:
    """Issue a revocable 'mcp' token (used by external MCP clients and Genie web chat)."""
    settings = get_settings()
    ttl = timedelta(days=settings.MCP_TOKEN_TTL_DAYS)
    raw_token, doc = await _issue_token(
        db,
        user_id=user_id,
        kind="mcp",
        label=req.label,
        ttl=ttl,
    )
    return raw_token, to_token_info(doc)


async def list_mcp_tokens(db: AsyncDatabase, user_id: str) -> list[TokenInfo]:
    docs = await tokens_repo.list_user_tokens(db, user_id)
    return [to_token_info(doc) for doc in docs]


async def revoke_mcp_token(db: AsyncDatabase, user_id: str, token_id: str) -> None:
    # Check ownership strictly by user_id; missing or another user's token returns NOT_FOUND (A5).
    existing = await tokens_repo.get_token_for_user(db, user_id, token_id)
    if existing is None or existing.get("kind") != "mcp":
        raise AppError(ErrorCode.NOT_FOUND, "Token not found.", 404)
    await tokens_repo.revoke_token_by_id(db, user_id, token_id)


async def create_eval_token(db: AsyncDatabase, req: EvalTokenRequest) -> str:
    """Create a fresh isolated eval user with a full profile and no password login."""
    settings = get_settings()
    lat, lng = await _get_city_coords(db, req.city)
    now = datetime.now(timezone.utc)
    uid = f"u_{uuid4().hex}"
    user_doc = {
        "_id": uid,
        "email": f"eval-{uuid4().hex}@eval.twiggy.local",
        "name": "Eval User",
        "password_hash": None,
        "city": req.city,
        "address": f"City Centre, {req.city}",
        "lat": lat,
        "lng": lng,
        "diet": req.diet,
        "allergens": req.allergens,
        "budget": req.budget,
        "is_eval": True,
        "created_at": now,
        "updated_at": now,
    }
    await users_repo.insert_user(db, user_doc)

    ttl = timedelta(hours=settings.EVAL_TOKEN_TTL_HOURS)
    raw_token, _ = await _issue_token(
        db,
        user_id=uid,
        kind="eval",
        label="Eval token",
        ttl=ttl,
    )
    return raw_token


async def resolve_user_from_token(
    db: AsyncDatabase,
    raw_token: str,
    *,
    allowed_kinds: tuple[str, ...],
) -> UserResponse:
    if not raw_token:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Authentication required.", 401)
    token_doc = await tokens_repo.get_active_token_by_hash(
        db,
        hash_token(raw_token),
        allowed_kinds=allowed_kinds,
    )
    if token_doc is None:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Invalid or expired token.", 401)
    user_doc = await users_repo.get_user_by_id(db, token_doc["user_id"])
    if user_doc is None:
        raise AppError(ErrorCode.UNAUTHENTICATED, "Authentication required.", 401)
    return to_user_response(user_doc)
