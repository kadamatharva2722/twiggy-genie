from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db import ping_db

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health_check() -> JSONResponse:
    """Public liveness check returning only status and db connectivity."""
    ok = await ping_db()
    if ok:
        return JSONResponse(status_code=200, content={"status": "ok", "db": "ok"})
    return JSONResponse(status_code=503, content={"status": "degraded", "db": "error"})
