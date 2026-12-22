from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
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
from app.errors import register_exception_handlers
from app.mcp_server.server import build_mcp_server, create_mcp_asgi_app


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
    return application


app = create_app()
