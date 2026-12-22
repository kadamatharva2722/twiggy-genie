from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

# Rule U2: restaurant description MUST NEVER leave the database layer.
NO_DESCRIPTION_PROJECTION: dict[str, int] = {"description": 0}


async def get_restaurant_by_id(
    db: AsyncDatabase,
    restaurant_id: str,
    *,
    session: AsyncClientSession | None = None,
) -> dict[str, Any] | None:
    return await db["restaurants"].find_one(
        {"_id": restaurant_id},
        NO_DESCRIPTION_PROJECTION,
        session=session,
    )


async def list_restaurants_by_city(
    db: AsyncDatabase,
    city: str,
    *,
    open_only: bool = True,
    cuisine: str | None = None,
    min_rating: float | None = None,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {"city": city}
    if open_only:
        query["is_open"] = True
    if min_rating is not None:
        query["rating"] = {"$gte": min_rating}
    cursor = db["restaurants"].find(query, NO_DESCRIPTION_PROJECTION)
    docs = await cursor.to_list(length=500)
    if cuisine is not None:
        needle = " ".join(cuisine.strip().split()).lower()
        docs = [d for d in docs if needle in str(d.get("cuisine", "")).lower()]
    return docs
