from __future__ import annotations

from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI

from app.main import _mount_spa, create_app


@pytest.mark.asyncio
async def test_spa_fallback_never_shadows_api_mcp_docs_or_missing_assets() -> None:
    app = create_app()
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        # Unknown /api/* paths MUST return JSON 404 (never HTML)
        for path in ("/api/does-not-exist", "/api/nested/unknown"):
            resp = await client.get(path)
            assert resp.status_code == 404, f"Expected 404 for {path}"
            assert "application/json" in resp.headers.get("content-type", "")
            assert resp.json()["error"]["code"] == "NOT_FOUND"

        # Unknown /mcp/* paths MUST return JSON 404 (never HTML)
        mcp_sub = await client.get("/mcp/unknown")
        assert mcp_sub.status_code == 404
        assert "application/json" in mcp_sub.headers.get("content-type", "")

        # Exact /mcp route still hits MCP auth middleware (401 without Bearer)
        mcp_root = await client.get("/mcp")
        assert mcp_root.status_code == 401

        # /docs and /openapi.json remain served by FastAPI
        docs_resp = await client.get("/docs")
        assert docs_resp.status_code == 200
        assert "swagger" in docs_resp.text.lower()

        openapi_resp = await client.get("/openapi.json")
        assert openapi_resp.status_code == 200
        assert "application/json" in openapi_resp.headers.get("content-type", "")

        # Missing asset files MUST return 404 (never index.html)
        for asset in ("/assets/does-not-exist.js", "/missing-script.js", "/favicon.ico"):
            resp = await client.get(asset)
            assert resp.status_code == 404, f"Expected 404 for {asset}"
            assert "text/html" not in resp.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_spa_fallback_serves_index_and_blocks_traversal(tmp_path: Path) -> None:
    # Build a synthetic static directory so this test passes even before npm run build
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (tmp_path / "index.html").write_text("<!doctype html><html><body>SPA</body></html>", encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("nope", encoding="utf-8")

    mini = FastAPI()

    @mini.get("/api/ping")
    async def ping():
        return {"ok": True}

    _mount_spa(mini, static_dir=tmp_path)

    transport = httpx2.ASGITransport(app=mini)
    async with httpx2.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        # Existing SPA routes return index.html
        for route in ("/", "/login", "/signup", "/profile", "/connect"):
            resp = await client.get(route)
            assert resp.status_code == 200, f"Expected 200 for {route}"
            assert "SPA" in resp.text

        # Existing built asset returns JS content
        js = await client.get("/assets/app.js")
        assert js.status_code == 200
        assert "console.log('ok')" in js.text

        # Missing asset returns 404, never index.html
        miss = await client.get("/assets/missing.js")
        assert miss.status_code == 404
        assert "SPA" not in miss.text

        # Unknown API route returns JSON 404
        api_miss = await client.get("/api/nope")
        assert api_miss.status_code == 404
        assert api_miss.json()["error"]["code"] == "NOT_FOUND"

        # Existing API route still works
        assert (await client.get("/api/ping")).json() == {"ok": True}

        # Traversal outside static dir is blocked
        trav = await client.get("/../secret.txt")
        assert trav.status_code == 404
        assert "nope" not in trav.text
