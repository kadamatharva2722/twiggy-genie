from typing import Any

from pymongo.asynchronous.database import AsyncDatabase


async def get_city_centre(db: AsyncDatabase, city: str) -> dict[str, Any] | None:
    return await db["cities"].find_one({"_id": city})
