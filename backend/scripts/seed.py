from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from pymongo import UpdateOne
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings, normalize_allergens, normalize_city
from app.db import create_mongo_client, ensure_indexes

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _load_json(filename: str) -> list[dict[str, Any]]:
    path = DATA_DIR / filename
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected list in {filename}")
    return data


async def seed_database(db: AsyncDatabase) -> dict[str, int]:
    """Idempotently seed restaurants, dishes, city centres, and indexes.

    Preserves dataset IDs (R001.., D0001..) verbatim as string _id.
    Safe to run repeatedly with zero duplicates.
    """
    restaurants_raw = _load_json("restaurants.json")
    dishes_raw = _load_json("dishes.json")

    city_coords: dict[str, list[tuple[float, float]]] = defaultdict(list)
    restaurant_ops: list[UpdateOne] = []
    for row in restaurants_raw:
        rest_id = str(row["id"])
        city = normalize_city(row["city"])
        lat = float(row["lat"])
        lng = float(row["lng"])
        city_coords[city].append((lat, lng))
        doc = {
            "_id": rest_id,
            "name": str(row["name"]),
            "city": city,
            "cuisine": str(row["cuisine"]),
            "description": str(row.get("description", "")),
            "lat": lat,
            "lng": lng,
            "rating": float(row["rating"]),
            "open_hours": str(row.get("open_hours", "")),
            "is_open": bool(row["is_open"]),
            "price_band": int(row["price_band"]),
        }
        restaurant_ops.append(UpdateOne({"_id": rest_id}, {"$set": doc}, upsert=True))

    dish_ops: list[UpdateOne] = []
    for row in dishes_raw:
        dish_id = str(row["id"])
        allergens = normalize_allergens(list(row.get("allergens", [])))
        doc = {
            "_id": dish_id,
            "restaurant_id": str(row["restaurant_id"]),
            "name": str(row["name"]),
            "veg_type": str(row["veg_type"]).strip().lower(),
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "allergens": allergens,
            "price": int(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
        }
        dish_ops.append(UpdateOne({"_id": dish_id}, {"$set": doc}, upsert=True))

    city_ops: list[UpdateOne] = []
    for city, coords in sorted(city_coords.items()):
        avg_lat = round(sum(c[0] for c in coords) / len(coords), 6)
        avg_lng = round(sum(c[1] for c in coords) / len(coords), 6)
        city_doc = {
            "_id": city,
            "name": city,
            "lat": avg_lat,
            "lng": avg_lng,
            "restaurant_count": len(coords),
        }
        city_ops.append(UpdateOne({"_id": city}, {"$set": city_doc}, upsert=True))

    if restaurant_ops:
        await db["restaurants"].bulk_write(restaurant_ops, ordered=False)
    if dish_ops:
        await db["dishes"].bulk_write(dish_ops, ordered=False)
    if city_ops:
        await db["cities"].bulk_write(city_ops, ordered=False)

    await ensure_indexes(db)

    return {
        "restaurants": await db["restaurants"].count_documents({}),
        "dishes": await db["dishes"].count_documents({}),
        "cities": await db["cities"].count_documents({}),
    }


async def _main() -> None:
    settings = get_settings()
    if not settings.MONGODB_URI:
        raise RuntimeError("MONGODB_URI is not configured in environment or root .env")
    client = create_mongo_client(settings.MONGODB_URI)
    try:
        db = client[settings.MONGODB_DB_NAME]
        counts = await seed_database(db)
        print(
            f"Seed complete (db={settings.MONGODB_DB_NAME}): "
            f"restaurants={counts['restaurants']}, "
            f"dishes={counts['dishes']}, "
            f"cities={counts['cities']}"
        )
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(_main())
