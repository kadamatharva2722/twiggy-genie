from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from pymongo.asynchronous.database import AsyncDatabase

from app.db import get_client
from app.security import hash_token
from scripts.seed import seed_database


@pytest.mark.asyncio
async def test_transactions_commit_and_abort_on_replica_set(test_db: AsyncDatabase) -> None:
    client = get_client()
    assert client is not None
    col = test_db["_tx_probe"]

    # Commit path
    async with client.start_session() as session:
        async with await session.start_transaction():
            await col.insert_one({"_id": "tx_commit", "v": 1}, session=session)
    assert await col.find_one({"_id": "tx_commit"}) == {"_id": "tx_commit", "v": 1}

    # Abort path
    async with client.start_session() as session:
        async with await session.start_transaction():
            await col.insert_one({"_id": "tx_abort", "v": 2}, session=session)
            await session.abort_transaction()
    assert await col.find_one({"_id": "tx_abort"}) is None


@pytest.mark.asyncio
async def test_seed_counts_ids_and_idempotency(test_db: AsyncDatabase) -> None:
    assert await test_db["restaurants"].count_documents({}) == 120
    assert await test_db["dishes"].count_documents({}) == 3000
    assert await test_db["cities"].count_documents({}) == 6

    r001 = await test_db["restaurants"].find_one({"_id": "R001"})
    r007 = await test_db["restaurants"].find_one({"_id": "R007"})
    d0001 = await test_db["dishes"].find_one({"_id": "D0001"})
    assert r001 is not None
    assert r007 is not None and r007["name"] == "Dosa Junction 7"
    assert d0001 is not None and d0001["restaurant_id"] == "R001"

    # Seeding a second time must produce zero duplicates
    counts_second = await seed_database(test_db)
    assert counts_second == {"restaurants": 120, "dishes": 3000, "cities": 6}


@pytest.mark.asyncio
async def test_signup_login_logout_wrong_password_and_argon2(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    r = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "  Asha   Rao ",
            "email": "ASHA@EXAMPLE.COM",
            "password": "StrongPassword123!",
            "city": "  pUne  ",
            "diet": "  VEG ",
            "allergens": ["  Peanut ", "FISH", "peanut "],
            "budget": 600,
        },
    )
    assert r.status_code == 201
    user = r.json()["user"]
    assert user["city"] == "Pune"
    assert user["diet"] == "veg"
    assert user["allergens"] == ["peanut", "fish"]
    assert user["email"] == "asha@example.com"
    assert user["is_eval"] is False

    # Verify Argon2id hash stored in DB (never raw password)
    stored_user = await test_db["users"].find_one({"_id": user["id"]})
    assert stored_user is not None
    assert stored_user["password_hash"].startswith("$argon2id$")
    assert "StrongPassword123!" not in stored_user["password_hash"]

    # Wrong password rejected
    bad_login = await async_client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error"]["code"] == "UNAUTHENTICATED"

    # Logout revokes session
    logout_res = await async_client.post("/api/auth/logout")
    assert logout_res.status_code == 200
    me_after_logout = await async_client.get("/api/auth/me")
    assert me_after_logout.status_code == 401

    # Valid login works again
    ok_login = await async_client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "StrongPassword123!"},
    )
    assert ok_login.status_code == 200
    me_ok = await async_client.get("/api/auth/me")
    assert me_ok.status_code == 200
    assert me_ok.json()["user"]["id"] == user["id"]


@pytest.mark.asyncio
async def test_expired_token_rejected_even_before_ttl_sweep(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    await async_client.post(
        "/api/auth/signup",
        json={
            "name": "Dev",
            "email": "dev@example.com",
            "password": "StrongPassword123!",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": [],
        },
    )
    tok_res = await async_client.post("/api/auth/tokens", json={"label": "Cursor"})
    assert tok_res.status_code == 201
    raw_token = tok_res.json()["token"]
    token_id = tok_res.json()["token_info"]["id"]

    # DB must store only SHA-256 hash, never raw token
    stored_tok = await test_db["tokens"].find_one({"_id": token_id})
    assert stored_tok is not None
    assert stored_tok["token_hash"] == hash_token(raw_token)
    assert stored_tok["token_hash"] != raw_token

    # Force expires_at into the past without deleting (simulates late TTL sweep)
    past = datetime.now(timezone.utc) - timedelta(seconds=5)
    await test_db["tokens"].update_one({"_id": token_id}, {"$set": {"expires_at": past}})

    # Even though doc still exists in MongoDB, API must reject with 401
    res = await async_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {raw_token}"},
    )
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.asyncio
async def test_cross_user_isolation(
    async_client: AsyncClient,
) -> None:
    # Create User A and an MCP token for User A
    res_a = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "User A",
            "email": "a@example.com",
            "password": "PasswordA123!",
            "city": "Mumbai",
            "diet": "veg",
            "allergens": ["peanut"],
        },
    )
    assert res_a.status_code == 201
    tok_a = await async_client.post("/api/auth/tokens", json={"label": "A-token"})
    assert tok_a.status_code == 201
    tok_a_id = tok_a.json()["token_info"]["id"]
    await async_client.post("/api/auth/logout")

    # Create User B
    res_b = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "User B",
            "email": "b@example.com",
            "password": "PasswordB123!",
            "city": "Delhi",
            "diet": "nonveg",
            "allergens": [],
        },
    )
    assert res_b.status_code == 201
    user_b_id = res_b.json()["user"]["id"]

    # User B cannot see User A's token list
    b_tokens = await async_client.get("/api/auth/tokens")
    assert b_tokens.status_code == 200
    assert b_tokens.json()["tokens"] == []

    # User B cannot revoke User A's token -> NOT_FOUND (404)
    revoke_attempt = await async_client.delete(f"/api/auth/tokens/{tok_a_id}")
    assert revoke_attempt.status_code == 404
    assert revoke_attempt.json()["error"]["code"] == "NOT_FOUND"

    # Profile always belongs to User B
    prof = await async_client.get("/api/profile")
    assert prof.status_code == 200
    assert prof.json()["user"]["id"] == user_b_id


@pytest.mark.asyncio
async def test_eval_token_with_and_without_budget_and_no_password_login(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    # With budget + mixed case/spaces
    r1 = await async_client.post(
        "/api/eval/token",
        json={
            "diet": "  JAIN ",
            "allergens": ["  Tree_Nut ", "dairy "],
            "city": "  hyderabad  ",
            "budget": 750,
        },
    )
    assert r1.status_code == 200
    tok1 = r1.json()["token"]
    me1 = await async_client.get("/api/profile", headers={"Authorization": f"Bearer {tok1}"})
    assert me1.status_code == 200
    u1 = me1.json()["user"]
    centre_hyd = await test_db["cities"].find_one({"_id": "Hyderabad"})
    assert centre_hyd is not None
    assert u1["email"].endswith("@eval.twiggy.local")
    assert u1["city"] == "Hyderabad"
    assert u1["lat"] == centre_hyd["lat"]
    assert u1["lng"] == centre_hyd["lng"]
    assert u1["address"] == "City Centre, Hyderabad"
    assert u1["diet"] == "jain"
    assert u1["allergens"] == ["tree_nut", "dairy"]
    assert u1["budget"] == 750
    assert u1["is_eval"] is True

    # Eval user must NOT be able to log in with any password
    login_attempt = await async_client.post(
        "/api/auth/login",
        json={"email": u1["email"], "password": "any-password-123"},
    )
    assert login_attempt.status_code == 401

    # Without budget -> defaults to 500
    r2 = await async_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Chennai"},
    )
    assert r2.status_code == 200
    tok2 = r2.json()["token"]
    me2 = await async_client.get("/api/profile", headers={"Authorization": f"Bearer {tok2}"})
    assert me2.status_code == 200
    assert me2.json()["user"]["budget"] == 500


@pytest.mark.asyncio
async def test_eval_token_rejects_unknown_city_diet_allergen_with_422(
    async_client: AsyncClient,
) -> None:
    bad_city = await async_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Atlantis"},
    )
    assert bad_city.status_code == 422

    bad_diet = await async_client.post(
        "/api/eval/token",
        json={"diet": "vegan", "allergens": [], "city": "Pune"},
    )
    assert bad_diet.status_code == 422

    bad_allergen = await async_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["pollen"], "city": "Pune"},
    )
    assert bad_allergen.status_code == 422


@pytest.mark.asyncio
async def test_unknown_fields_cannot_set_protected_fields(
    async_client: AsyncClient,
) -> None:
    # Signup rejects user_id, is_eval, lat, lng, password_hash
    for extra in (
        {"user_id": "u_admin"},
        {"is_eval": True},
        {"lat": 0.0, "lng": 0.0},
        {"password_hash": "$argon2id$fake"},
    ):
        payload = {
            "name": "Hacker",
            "email": "hacker@example.com",
            "password": "SafePassword123!",
            "city": "Pune",
            "diet": "veg",
            "allergens": [],
            **extra,
        }
        res = await async_client.post("/api/auth/signup", json=payload)
        assert res.status_code == 422, f"Expected 422 for extra field {extra}"

    # Create valid user then try PATCH /api/profile with protected fields
    ok = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "Legit",
            "email": "legit@example.com",
            "password": "SafePassword123!",
            "city": "Pune",
            "diet": "veg",
            "allergens": [],
        },
    )
    assert ok.status_code == 201
    for extra in (
        {"user_id": "u_other"},
        {"is_eval": True},
        {"lat": 12.34},
        {"lng": 56.78},
        {"password_hash": "$argon2id$fake"},
    ):
        res = await async_client.patch("/api/profile", json=extra)
        assert res.status_code == 422, f"Expected 422 for profile extra field {extra}"

    # Eval token must IGNORE unknown fields (never apply them) and return 200
    res_eval = await async_client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "city": "Pune",
            "user_id": "u_other",
            "is_eval": False,
            "lat": 1.0,
            "lng": 2.0,
            "password_hash": "$argon2id$fake",
        },
    )
    assert res_eval.status_code == 200
    tok = res_eval.json()["token"]
    prof_res = await async_client.get("/api/profile", headers={"Authorization": f"Bearer {tok}"})
    assert prof_res.status_code == 200
    prof = prof_res.json()["user"]
    assert prof["id"] != "u_other"
    assert prof["is_eval"] is True
    assert prof["lat"] != 1.0
    assert prof["lng"] != 2.0


@pytest.mark.asyncio
async def test_validation_error_never_echoes_password_or_token(
    async_client: AsyncClient,
) -> None:
    secret_pw = "SuperSecretPasswordXYZ987!"
    res = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "Bad",
            "email": "not-an-email",
            "password": secret_pw,
            "city": "Pune",
            "diet": "veg",
        },
    )
    assert res.status_code == 422
    assert secret_pw not in res.text

    short_pw = "short!"
    res2 = await async_client.post(
        "/api/auth/login",
        json={"email": "bad-email", "password": short_pw},
    )
    assert res2.status_code == 422
    assert short_pw not in res2.text

    # Unknown field containing a secret token string on strict signup must not echo either
    secret_tok = "tok_live_SECRET_VALUE_DO_NOT_ECHO"
    res3 = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "Bad",
            "email": "bad2@example.com",
            "password": "SafePassword123!",
            "city": "Pune",
            "diet": "veg",
            "token": secret_tok,
        },
    )
    assert res3.status_code == 422
    assert secret_tok not in res3.text


@pytest.mark.asyncio
async def test_rate_limits_eval_signup_and_login(
    async_client: AsyncClient,
) -> None:
    # Eval token allows at least 60/min
    for i in range(60):
        res = await async_client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Pune"},
        )
        assert res.status_code == 200, f"Call {i + 1} failed unexpectedly: {res.status_code}"
    res_61 = await async_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Pune"},
    )
    assert res_61.status_code == 429
    assert res_61.json()["error"]["code"] == "RATE_LIMITED"
    assert "Retry-After" in res_61.headers

    # Login rate limit (default 10/min)
    for _ in range(10):
        r = await async_client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "wrongpassword"},
        )
        assert r.status_code == 401
    r_login_limit = await async_client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrongpassword"},
    )
    assert r_login_limit.status_code == 429

    # Signup rate limit (default 10/min)
    for idx in range(10):
        r = await async_client.post(
            "/api/auth/signup",
            json={
                "name": f"User {idx}",
                "email": f"rl{idx}@example.com",
                "password": "SafePassword123!",
                "city": "Pune",
                "diet": "veg",
            },
        )
        assert r.status_code == 201
    r_signup_limit = await async_client.post(
        "/api/auth/signup",
        json={
            "name": "User 11",
            "email": "rl11@example.com",
            "password": "SafePassword123!",
            "city": "Pune",
            "diet": "veg",
        },
    )
    assert r_signup_limit.status_code == 429
