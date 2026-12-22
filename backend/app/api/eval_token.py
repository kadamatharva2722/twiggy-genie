from fastapi import APIRouter, Depends, Request
from pymongo.asynchronous.database import AsyncDatabase

from app.api.deps import get_client_ip
from app.config import get_settings
from app.db import get_db
from app.models.auth import EvalTokenRequest, EvalTokenResponse
from app.rate_limit import rate_limiter
from app.services import auth_service

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
async def create_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    db: AsyncDatabase = Depends(get_db),
) -> EvalTokenResponse:
    settings = get_settings()
    rate_limiter.check("eval_token", get_client_ip(request), settings.RATE_LIMIT_EVAL_PER_MIN)
    token = await auth_service.create_eval_token(db, payload)
    return EvalTokenResponse(token=token)
