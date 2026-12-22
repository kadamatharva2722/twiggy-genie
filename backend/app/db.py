from __future__ import annotations

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings

_client: AsyncMongoClient | None = None
_db: AsyncDatabase | None = None
_override_db_name: str | None = None


def create_mongo_client(uri: str) -> AsyncMongoClient:
    """Create a timezone-aware PyMongo AsyncMongoClient. Never logs or prints URI."""
    return AsyncMongoClient(
        uri,
        tz_aware=True,
        serverSelectionTimeoutMS=5000,
    )


async def connect_db(uri: str | None = None, db_name: str | None = None) -> AsyncDatabase | None:
    global _client, _db, _override_db_name
    settings = get_settings()
    target_uri = settings.MONGODB_URI if uri is None else uri
    target_db = db_name or settings.MONGODB_DB_NAME
    if not target_uri:
        _client = None
        _db = None
        return None
    _client = create_mongo_client(target_uri)
    _override_db_name = target_db
    _db = _client[target_db]
    return _db


async def close_db() -> None:
    global _client, _db
    if _client is not None:
        await _client.close()
    _client = None
    _db = None


def get_client() -> AsyncMongoClient | None:
    return _client


def get_db() -> AsyncDatabase:
    if _db is None:
        raise RuntimeError("Database is not connected")
    return _db


async def ping_db() -> bool:
    if _client is None:
        return False
    try:
        await _client.admin.command("ping")
        return True
    except Exception:
        return False


async def ensure_indexes(db: AsyncDatabase) -> None:
    """Create idempotent indexes across all Twiggy Genie collections."""
    # users
    await db["users"].create_index([("email", ASCENDING)], unique=True, name="uniq_users_email")
    await db["users"].create_index(
        [("is_eval", ASCENDING), ("created_at", ASCENDING)], name="idx_users_eval_created"
    )

    # tokens (TTL index may lag; code always enforces expires_at > now)
    await db["tokens"].create_index(
        [("token_hash", ASCENDING)], unique=True, name="uniq_tokens_hash"
    )
    await db["tokens"].create_index(
        [("user_id", ASCENDING), ("kind", ASCENDING)], name="idx_tokens_user_kind"
    )
    await db["tokens"].create_index(
        [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_tokens_expires"
    )

    # restaurants
    await db["restaurants"].create_index(
        [("city", ASCENDING), ("is_open", ASCENDING), ("rating", DESCENDING)],
        name="idx_restaurants_city_open_rating",
    )
    await db["restaurants"].create_index(
        [("city", ASCENDING), ("cuisine", ASCENDING)], name="idx_restaurants_city_cuisine"
    )

    # dishes
    await db["dishes"].create_index(
        [("restaurant_id", ASCENDING), ("price", ASCENDING)], name="idx_dishes_rest_price"
    )
    await db["dishes"].create_index(
        [("restaurant_id", ASCENDING), ("veg_type", ASCENDING), ("jain_friendly", ASCENDING)],
        name="idx_dishes_rest_diet",
    )
    await db["dishes"].create_index([("allergens", ASCENDING)], name="idx_dishes_allergens")
    await db["dishes"].create_index(
        [("spice_level", ASCENDING), ("price", ASCENDING)], name="idx_dishes_spice_price"
    )

    # carts
    await db["carts"].create_index([("user_id", ASCENDING)], unique=True, name="uniq_carts_user")

    # confirmations (TTL keeps 1h after expiry for clean CONFIRMATION_INVALID checks)
    await db["confirmations"].create_index(
        [("user_id", ASCENDING), ("used_at", ASCENDING), ("expires_at", ASCENDING)],
        name="idx_confirmations_user_state",
    )
    await db["confirmations"].create_index(
        [("expires_at", ASCENDING)], expireAfterSeconds=3600, name="ttl_confirmations_expires"
    )

    # orders
    await db["orders"].create_index(
        [("user_id", ASCENDING), ("placed_at", DESCENDING)], name="idx_orders_user_placed"
    )
    await db["orders"].create_index(
        [("confirmation_id", ASCENDING)], unique=True, name="uniq_orders_confirmation_id"
    )

    # conversations
    await db["conversations"].create_index(
        [("user_id", ASCENDING), ("updated_at", DESCENDING)], name="idx_conversations_user_updated"
    )
