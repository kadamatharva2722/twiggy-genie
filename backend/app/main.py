from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.eval_token import router as eval_token_router
from app.api.health import router as health_router
from app.api.orders import router as orders_router
from app.api.profile import router as profile_router
from app.config import get_settings, validate_startup_settings
from app.db import close_db, connect_db
from app.errors import AppError, ErrorCode, register_exception_handlers
from app.mcp_server.server import build_mcp_server, create_mcp_asgi_app

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
_RESERVED_PREFIXES = frozenset({"api", "mcp", "docs", "redoc", "openapi.json", "assets"})


def _json_404() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "code": ErrorCode.NOT_FOUND.value,
                "message": "Not found.",
                "details": {},
            }
        },
    )


def _mount_spa(application: FastAPI, static_dir: Path | None = None) -> None:
    """Serve built React SPA from backend/static without shadowing API, MCP, docs, or assets."""
    target = (static_dir or STATIC_DIR).resolve()
    assets_dir = target / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=assets_dir), name="spa-assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        rel = full_path.lstrip("/")
        first_seg = rel.split("/", 1)[0] if rel else ""
        if first_seg in _RESERVED_PREFIXES:
            return _json_404()

        if not target.is_dir():
            return _json_404()

        if rel:
            candidate = (target / rel).resolve()
            if not candidate.is_relative_to(target):
                return _json_404()
            if candidate.is_file():
                return FileResponse(candidate)
            # Missing file with extension (e.g. /missing.js, /robots.txt) must return 404, not index.html.
            if "." in Path(rel).name:
                return _json_404()

        index_file = target / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
        return _json_404()


def create_app() -> FastAPI:
    get_settings()
    mcp_server = build_mcp_server()
    mcp_asgi_endpoint = create_mcp_asgi_app(mcp_server)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        settings = get_settings()
        validate_startup_settings(settings)
        await connect_db()
        try:
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(mcp_server.session_manager.run())
                yield
        finally:
            await close_db()

    application = FastAPI(
        title="Twiggy Genie API",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(profile_router)
    application.include_router(eval_token_router)
    application.include_router(catalog_router)
    application.include_router(cart_router)
    application.include_router(orders_router)
    application.include_router(chat_router)

    # Exact /mcp route: no 307 trailing-slash redirect.
    application.router.routes.append(
        Route("/mcp", endpoint=mcp_asgi_endpoint, methods=["GET", "POST", "DELETE"])
    )
    _mount_spa(application)
    return application


app = create_app()
