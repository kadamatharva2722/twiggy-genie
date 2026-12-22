from datetime import datetime, timezone
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase


async def get_cart_by_user(
    db: AsyncDatabase,
    user_id: str,
    *,
    session: AsyncClientSession | None = None,
) -> dict[str, Any] | None:
    return await db["carts"].find_one({"user_id": user_id}, session=session)


async def upsert_cart(
    db: AsyncDatabase,
    user_id: str,
    *,
    restaurant_id: str | None,
    items: list[dict[str, Any]],
    constraints: dict[str, Any],
    session: AsyncClientSession | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    doc = {
        "_id": user_id,
        "user_id": user_id,
        "restaurant_id": restaurant_id,
        "items": items,
        "constraints": constraints,
        "updated_at": now,
    }
    await db["carts"].replace_one({"_id": user_id, "user_id": user_id}, doc, upsert=True, session=session)
    return doc


async def save_cart_constraints(
    db: AsyncDatabase,
    user_id: str,
    constraints: dict[str, Any],
) -> None:
    """Persist tightened constraints even when a cart mutation is rejected."""
    now = datetime.now(timezone.utc)
    await db["carts"].update_one(
        {"_id": user_id, "user_id": user_id},
        {
            "$set": {"constraints": constraints, "updated_at": now},
            "$setOnInsert": {"restaurant_id": None, "items": []},
        },
        upsert=True,
    )


async def delete_cart(
    db: AsyncDatabase,
    user_id: str,
    *,
    session: AsyncClientSession | None = None,
) -> bool:
    res = await db["carts"].delete_one({"_id": user_id, "user_id": user_id}, session=session)
    return res.deleted_count == 1
