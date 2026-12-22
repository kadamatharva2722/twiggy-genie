from fastapi import APIRouter, Depends, Request, Response
from pymongo.asynchronous.database import AsyncDatabase

from app.api.deps import (
    get_client_ip,
    get_current_cookie_user,
    get_current_user,
    get_session_cookie_token,
)
from app.config import get_settings
from app.db import get_db
from app.models.auth import (
    AuthUserResponse,
    CreateTokenRequest,
    CreateTokenResponse,
    LoginRequest,
    OkResponse,
    SignupRequest,
    TokenListResponse,
    UserResponse,
)
from app.rate_limit import rate_limiter
from app.security import clear_session_cookie, set_session_cookie
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", response_model=AuthUserResponse, status_code=201)
async def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: AsyncDatabase = Depends(get_db),
) -> AuthUserResponse:
    settings = get_settings()
    rate_limiter.check("signup", get_client_ip(request), settings.RATE_LIMIT_SIGNUP_PER_MIN)
    user, raw_token, max_age = await auth_service.signup(db, payload)
    set_session_cookie(
        response,
        raw_token,
        max_age_seconds=max_age,
        secure=settings.cookie_secure_effective,
    )
    return AuthUserResponse(user=user)


@router.post("/login", response_model=AuthUserResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncDatabase = Depends(get_db),
) -> AuthUserResponse:
    settings = get_settings()
    rate_limiter.check("login", get_client_ip(request), settings.RATE_LIMIT_LOGIN_PER_MIN)
    user, raw_token, max_age = await auth_service.login(db, payload)
    set_session_cookie(
        response,
        raw_token,
        max_age_seconds=max_age,
        secure=settings.cookie_secure_effective,
    )
    return AuthUserResponse(user=user)


@router.post("/logout", response_model=OkResponse)
async def logout(
    request: Request,
    response: Response,
    current_user: UserResponse = Depends(get_current_cookie_user),
    db: AsyncDatabase = Depends(get_db),
) -> OkResponse:
    settings = get_settings()
    await auth_service.logout(db, current_user.id, get_session_cookie_token(request))
    clear_session_cookie(response, secure=settings.cookie_secure_effective)
    return OkResponse(ok=True)


@router.get("/me", response_model=AuthUserResponse)
async def me(current_user: UserResponse = Depends(get_current_user)) -> AuthUserResponse:
    return AuthUserResponse(user=current_user)


@router.get("/tokens", response_model=TokenListResponse)
async def list_tokens(
    current_user: UserResponse = Depends(get_current_cookie_user),
    db: AsyncDatabase = Depends(get_db),
) -> TokenListResponse:
    tokens = await auth_service.list_mcp_tokens(db, current_user.id)
    return TokenListResponse(tokens=tokens)


@router.post("/tokens", response_model=CreateTokenResponse, status_code=201)
async def create_token(
    payload: CreateTokenRequest,
    current_user: UserResponse = Depends(get_current_cookie_user),
    db: AsyncDatabase = Depends(get_db),
) -> CreateTokenResponse:
    raw_token, info = await auth_service.create_mcp_token(db, current_user.id, payload)
    return CreateTokenResponse(token=raw_token, token_info=info)


@router.delete("/tokens/{token_id}", response_model=OkResponse)
async def revoke_token(
    token_id: str,
    current_user: UserResponse = Depends(get_current_cookie_user),
    db: AsyncDatabase = Depends(get_db),
) -> OkResponse:
    await auth_service.revoke_mcp_token(db, current_user.id, token_id)
    return OkResponse(ok=True)
