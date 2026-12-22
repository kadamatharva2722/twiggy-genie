from datetime import datetime, timezone
from typing import Any

from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase


async def insert_token(db: AsyncDatabase, token_doc: dict[str, Any]) -> dict[str, Any]:
    await db["tokens"].insert_one(token_doc)
    return token_doc


async def get_active_token_by_hash(
    db: AsyncDatabase,
    token_hash: str,
    *,
    allowed_kinds: tuple[str, ...] | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Lookup active token by SHA-256 hash. Always checks expires_at > now in code."""
    check_time = now or datetime.now(timezone.utc)
    query: dict[str, Any] = {
        "token_hash": token_hash,
        "revoked_at": None,
        "expires_at": {"$gt": check_time},
    }
    if allowed_kinds is not None:
        query["kind"] = {"$in": list(allowed_kinds)}
    return await db["tokens"].find_one(query)


async def list_user_tokens(db: AsyncDatabase, user_id: str) -> list[dict[str, Any]]:
    cursor = db["tokens"].find(
        {"user_id": user_id, "kind": "mcp"},
        {"token_hash": 0},
    ).sort("created_at", DESCENDING)
    return await cursor.to_list(length=200)


async def revoke_token_by_id(
    db: AsyncDatabase,
    user_id: str,
    token_id: str,
    *,
    now: datetime | None = None,
) -> bool:
    revoke_time = now or datetime.now(timezone.utc)
    res = await db["tokens"].update_one(
        {"_id": token_id, "user_id": user_id, "revoked_at": None},
        {"$set": {"revoked_at": revoke_time}},
    )
    return res.matched_count == 1


async def revoke_token_by_hash(
    db: AsyncDatabase,
    user_id: str,
    token_hash: str,
    *,
    now: datetime | None = None,
) -> bool:
    revoke_time = now or datetime.now(timezone.utc)
    res = await db["tokens"].update_one(
        {"token_hash": token_hash, "user_id": user_id, "revoked_at": None},
        {"$set": {"revoked_at": revoke_time}},
    )
    return res.matched_count == 1


async def get_token_for_user(
    db: AsyncDatabase,
    user_id: str,
    token_id: str,
) -> dict[str, Any] | None:
    return await db["tokens"].find_one({"_id": token_id, "user_id": user_id}, {"token_hash": 0})
