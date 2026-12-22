from fastapi import APIRouter, Depends
from pymongo.asynchronous.database import AsyncDatabase

from app.api.deps import get_current_cookie_user, get_current_user
from app.db import get_db
from app.models.auth import AuthUserResponse, ProfileUpdateRequest, UserResponse
from app.services import profile_service

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("", response_model=AuthUserResponse)
async def get_profile(
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> AuthUserResponse:
    user = await profile_service.get_profile(db, current_user.id)
    return AuthUserResponse(user=user)


@router.patch("", response_model=AuthUserResponse)
async def update_profile(
    payload: ProfileUpdateRequest,
    current_user: UserResponse = Depends(get_current_cookie_user),
    db: AsyncDatabase = Depends(get_db),
) -> AuthUserResponse:
    user = await profile_service.update_profile(db, current_user.id, payload)
    return AuthUserResponse(user=user)
