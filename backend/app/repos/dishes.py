from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase


async def get_dish_by_id(
    db: AsyncDatabase,
    dish_id: str,
    *,
    session: AsyncClientSession | None = None,
) -> dict[str, Any] | None:
    return await db["dishes"].find_one({"_id": dish_id}, session=session)


async def get_dishes_by_ids(
    db: AsyncDatabase,
    dish_ids: list[str],
    *,
    session: AsyncClientSession | None = None,
) -> dict[str, dict[str, Any]]:
    if not dish_ids:
        return {}
    cursor = db["dishes"].find({"_id": {"$in": list(set(dish_ids))}}, session=session)
    docs = await cursor.to_list(length=len(dish_ids) + 10)
    return {doc["_id"]: doc for doc in docs}


async def list_dishes_by_restaurant(
    db: AsyncDatabase,
    restaurant_id: str,
) -> list[dict[str, Any]]:
    cursor = db["dishes"].find({"restaurant_id": restaurant_id}).sort("_id", 1)
    return await cursor.to_list(length=500)


async def list_dishes_by_restaurants(
    db: AsyncDatabase,
    restaurant_ids: list[str],
) -> list[dict[str, Any]]:
    if not restaurant_ids:
        return []
    cursor = db["dishes"].find({"restaurant_id": {"$in": restaurant_ids}})
    return await cursor.to_list(length=5000)
