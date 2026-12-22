from datetime import datetime
from typing import Any

from pymongo import DESCENDING
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase


async def insert_order(
    db: AsyncDatabase,
    doc: dict[str, Any],
    *,
    session: AsyncClientSession,
) -> dict[str, Any]:
    await db["orders"].insert_one(doc, session=session)
    return doc


async def get_order_for_user(
    db: AsyncDatabase,
    user_id: str,
    order_id: str,
) -> dict[str, Any] | None:
    return await db["orders"].find_one({"_id": order_id, "user_id": user_id})


async def list_orders_for_user(
    db: AsyncDatabase,
    user_id: str,
) -> list[dict[str, Any]]:
    cursor = db["orders"].find({"user_id": user_id}).sort("placed_at", DESCENDING)
    return await cursor.to_list(length=200)


async def cancel_order_if_uncancelled(
    db: AsyncDatabase,
    user_id: str,
    order_id: str,
    *,
    cancelled_at: datetime,
    reason: str | None,
) -> dict[str, Any] | None:
    return await db["orders"].find_one_and_update(
        {"_id": order_id, "user_id": user_id, "cancelled_at": None},
        {"$set": {"cancelled_at": cancelled_at, "cancel_reason": reason}},
        return_document=True,
    )
