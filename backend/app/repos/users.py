from datetime import datetime, timezone
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase


async def insert_user(db: AsyncDatabase, user_doc: dict[str, Any]) -> dict[str, Any]:
    await db["users"].insert_one(user_doc)
    return user_doc


async def get_user_by_id(db: AsyncDatabase, user_id: str) -> dict[str, Any] | None:
    return await db["users"].find_one({"_id": user_id})


async def get_user_by_email(db: AsyncDatabase, email: str) -> dict[str, Any] | None:
    return await db["users"].find_one({"email": email.strip().lower()})


async def update_user_profile(
    db: AsyncDatabase,
    user_id: str,
    updates: dict[str, Any],
) -> dict[str, Any] | None:
    payload = dict(updates)
    payload["updated_at"] = datetime.now(timezone.utc)
    return await db["users"].find_one_and_update(
        {"_id": user_id},
        {"$set": payload},
        return_document=True,
    )
