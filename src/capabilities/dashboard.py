"""Localhost dashboard where Vander registers PC and Home Assistant access."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from src.capabilities.apply import apply_registration
from src.capabilities.catalog import public_status
from src.capabilities.ingest import ingest_rpc_payload
from src.capabilities.store import CapabilityStore
from src.storage.db import running_in_container
from src.tools.registry import prune_disabled_tools

logger = logging.getLogger("agent-Jinx_3932")

FRONTEND_FILE = (
    Path(__file__).resolve().parent.parent.parent / "frontend" / "capabilities.html"
)
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8788

_SESSION_REFRESH = None


def bind_session_refresh(callback) -> None:
    """Let HTTP saves refresh the live agent's tool list."""

    global _SESSION_REFRESH
    _SESSION_REFRESH = callback


def dashboard_port() -> int:
    import os

    raw = os.getenv("JINX_DASHBOARD_PORT", str(DEFAULT_PORT)).strip()
    try:
        return max(1024, min(int(raw), 65535))
    except ValueError:
        return DEFAULT_PORT


def dashboard_url() -> str:
    return f"http://{DEFAULT_HOST}:{dashboard_port()}"


def list_public_capabilities() -> dict[str, Any]:
    store = CapabilityStore()
    items = [public_status(record) for record in store.list_all()]
    return {"ok": True, "dashboard": dashboard_url(), "capabilities": items}


def register_from_frontend(body: dict[str, Any]) -> dict[str, Any]:
    records = ingest_rpc_payload(body)
    if not records:
        return {
            "ok": False,
            "error": "Nothing was saved. Check the capability fields and try again.",
        }
    applied = [apply_registration(record).kind for record in records]
    return {
        "ok": True,
        "saved": [public_status(record) for record in records],
        "applied": applied,
        "message": "Jinx has the registration. You can ask her to use it now.",
    }


async def refresh_live_agent_tools(agent: Any | None) -> None:
    if agent is None:
        return
    await prune_disabled_tools(agent)


async def start_local_dashboard() -> str | None:
    """Serve the registration page on localhost. Skip Cloud containers."""

    if running_in_container():
        logger.info("[Jinx Capabilities] dashboard skipped in container")
        return None

    try:
        from aiohttp import web
    except ImportError:
        logger.warning("[Jinx Capabilities] aiohttp missing; dashboard disabled")
        return None

    app = web.Application()
    app.router.add_get("/", _page)
    app.router.add_get("/api/capabilities", _get_caps)
    app.router.add_post("/api/capabilities", _post_caps)
    app.router.add_options("/api/capabilities", _options)

    runner = web.AppRunner(app)
    await runner.setup()
    port = dashboard_port()
    site = web.TCPSite(runner, DEFAULT_HOST, port)
    try:
        await site.start()
    except OSError as exc:
        logger.warning("[Jinx Capabilities] dashboard port %s busy: %s", port, exc)
        return None

    url = dashboard_url()
    logger.info("[Jinx Capabilities] dashboard listening at %s", url)
    return url


async def _page(request: Any) -> Any:
    from aiohttp import web

    if FRONTEND_FILE.exists():
        return web.FileResponse(FRONTEND_FILE)
    return web.Response(text="Jinx dashboard file is missing.", status=500)


async def _get_caps(request: Any) -> Any:
    from aiohttp import web

    return web.json_response(list_public_capabilities())


async def _post_caps(request: Any) -> Any:
    from aiohttp import web

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Send JSON."}, status=400)
    if not isinstance(body, dict):
        return web.json_response(
            {"ok": False, "error": "JSON object required."}, status=400
        )

    result = register_from_frontend(body)
    status = 200 if result.get("ok") else 400
    if result.get("ok") and _SESSION_REFRESH is not None:
        try:
            maybe = _SESSION_REFRESH()
            if hasattr(maybe, "__await__"):
                await maybe
        except Exception:
            logger.warning(
                "[Jinx Capabilities] live tool refresh failed", exc_info=True
            )
    return web.json_response(result, status=status)


async def _options(request: Any) -> Any:
    from aiohttp import web

    return web.Response(
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        }
    )
