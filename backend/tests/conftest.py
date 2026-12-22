from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pymongo.asynchronous.database import AsyncDatabase

from app import db as db_module
from app.config import get_settings
from app.main import app
from app.rate_limit import rate_limiter
from scripts.seed import seed_database


def _safe_test_db_name() -> str:
    settings = get_settings()
    main_db = settings.MONGODB_DB_NAME.strip()
    test_db = settings.effective_test_db_name.strip()
    if not test_db or test_db == main_db:
        raise RuntimeError(
            f"Refusing to run test cleanup: TEST_DB_NAME ({test_db!r}) "
            f"must be non-empty and different from MONGODB_DB_NAME ({main_db!r})."
        )
    return test_db


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> None:
    rate_limiter.reset()


@pytest_asyncio.fixture
async def test_db() -> AsyncIterator[AsyncDatabase]:
    settings = get_settings()
    if not settings.MONGODB_URI:
        pytest.fail("MONGODB_URI is not set in root .env or environment")

    test_db_name = _safe_test_db_name()
    db = await db_module.connect_db(uri=settings.MONGODB_URI, db_name=test_db_name)
    assert db is not None

    # Double-check runtime db name before touching any collection
    assert db.name != settings.MONGODB_DB_NAME, "Safety abort: connected to main DB!"

    # Clean mutable user/token/cart/confirmation/order/conversation/tx collections in TEST DB only
    for col in ("users", "tokens", "carts", "confirmations", "orders", "conversations", "_tx_probe"):
        await db[col].delete_many({})

    await seed_database(db)
    try:
        yield db
    finally:
        # Clean mutable test collections on teardown (still strictly inside test_db)
        if db.name != settings.MONGODB_DB_NAME:
            for col in ("users", "tokens", "carts", "confirmations", "orders", "conversations", "_tx_probe"):
                await db[col].delete_many({})
        await db_module.close_db()


@pytest_asyncio.fixture
async def async_client(test_db: AsyncDatabase) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
