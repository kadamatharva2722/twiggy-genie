from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase


_UNSET: Any = object()


async def create_conversation(
    db: AsyncDatabase,
    user_id: str,
    *,
    title: str,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    doc: dict[str, Any] = {
        "_id": f"conv_{uuid4().hex}",
        "user_id": user_id,
        "title": title[:80].strip() or "New order",
        "messages": [],
        "saved_constraints": {
            "diet": None,
            "exclude_allergens": [],
            "max_total": None,
            "min_spice": None,
            "max_spice": None,
            "max_eta_minutes": None,
        },
        "pending_confirmation": None,
        "pending_conflict": None,
        "next_order": None,
        "order_queue": [],
        "created_at": now,
        "updated_at": now,
    }
    await db["conversations"].insert_one(doc)
    return doc


async def get_conversation_for_user(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: str,
) -> dict[str, Any] | None:
    return await db["conversations"].find_one({"_id": conversation_id, "user_id": user_id})


async def list_conversations_for_user(
    db: AsyncDatabase,
    user_id: str,
) -> list[dict[str, Any]]:
    cursor = (
        db["conversations"]
        .find({"user_id": user_id}, {"messages": 0})
        .sort("updated_at", DESCENDING)
    )
    return await cursor.to_list(length=100)


async def update_conversation_state(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: str,
    *,
    messages: list[dict[str, Any]],
    saved_constraints: dict[str, Any],
    pending_confirmation: dict[str, Any] | None,
    pending_conflict: Any = _UNSET,
    next_order: Any = _UNSET,
    order_queue: Any = _UNSET,
) -> None:
    update_doc: dict[str, Any] = {
        "messages": messages,
        "saved_constraints": saved_constraints,
        "pending_confirmation": pending_confirmation,
        "updated_at": datetime.now(timezone.utc),
    }
    if pending_conflict is not _UNSET:
        update_doc["pending_conflict"] = pending_conflict
    if next_order is not _UNSET:
        update_doc["next_order"] = next_order
    if order_queue is not _UNSET:
        update_doc["order_queue"] = order_queue
    await db["conversations"].update_one(
        {"_id": conversation_id, "user_id": user_id},
        {"$set": update_doc},
    )


async def update_conversation_queue(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: str,
    *,
    order_queue: list[dict[str, Any]],
    next_order: dict[str, Any] | None,
) -> None:
    await db["conversations"].update_one(
        {"_id": conversation_id, "user_id": user_id},
        {
            "$set": {
                "order_queue": order_queue,
                "next_order": next_order,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )


async def delete_conversation_for_user(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: str,
) -> bool:
    res = await db["conversations"].delete_one({"_id": conversation_id, "user_id": user_id})
    return res.deleted_count == 1
