from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.errors import AppError, ErrorCode
from app.models.auth import ProfileUpdateRequest, UserResponse
from app.repos import cities as cities_repo
from app.repos import users as users_repo
from app.services.auth_service import to_user_response


async def get_profile(db: AsyncDatabase, user_id: str) -> UserResponse:
    user_doc = await users_repo.get_user_by_id(db, user_id)
    if user_doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "User not found.", 404)
    return to_user_response(user_doc)


async def update_profile(
    db: AsyncDatabase,
    user_id: str,
    req: ProfileUpdateRequest,
) -> UserResponse:
    updates: dict[str, Any] = {}
    if req.name is not None:
        updates["name"] = req.name
    if req.address is not None:
        updates["address"] = req.address
    if req.diet is not None:
        updates["diet"] = req.diet
    if req.allergens is not None:
        updates["allergens"] = req.allergens
    if req.budget is not None:
        updates["budget"] = req.budget
    if req.city is not None:
        centre = await cities_repo.get_city_centre(db, req.city)
        if centre is None:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"City centre not available for {req.city}.",
                status_code=422,
            )
        updates["city"] = req.city
        updates["lat"] = float(centre["lat"])
        updates["lng"] = float(centre["lng"])

    if not updates:
        return await get_profile(db, user_id)

    updated = await users_repo.update_user_profile(db, user_id, updates)
    if updated is None:
        raise AppError(ErrorCode.NOT_FOUND, "User not found.", 404)
    return to_user_response(updated)
