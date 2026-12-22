from datetime import datetime
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase


async def insert_confirmation(
    db: AsyncDatabase,
    doc: dict[str, Any],
) -> dict[str, Any]:
    await db["confirmations"].insert_one(doc)
    return doc


async def get_confirmation_for_user(
    db: AsyncDatabase,
    user_id: str,
    confirmation_id: str,
    *,
    session: AsyncClientSession | None = None,
) -> dict[str, Any] | None:
    return await db["confirmations"].find_one(
        {"_id": confirmation_id, "user_id": user_id},
        session=session,
    )


async def consume_confirmation_atomic(
    db: AsyncDatabase,
    user_id: str,
    confirmation_id: str,
    *,
    now: datetime,
    session: AsyncClientSession,
) -> bool:
    """Atomically mark an unused, unexpired confirmation as used."""
    res = await db["confirmations"].update_one(
        {
            "_id": confirmation_id,
            "user_id": user_id,
            "used_at": None,
            "expires_at": {"$gt": now},
        },
        {"$set": {"used_at": now}},
        session=session,
    )
    return res.matched_count == 1
