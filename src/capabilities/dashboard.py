"""Local JSON API for the jinx-os window. This process does not serve UI."""

from __future__ import annotations

import logging
from typing import Any

from src.capabilities.apply import apply_registration
from src.capabilities.catalog import FRONTEND_URL, public_status
from src.capabilities.ingest import ingest_rpc_payload
from src.capabilities.store import CapabilityStore
from src.capabilities.tokens import AGENT_NAME, token_from_request
from src.storage.db import running_in_container
from src.tools.registry import prune_disabled_tools

logger = logging.getLogger("agent-Jinx_3932")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8788
COMPUTER_ACTIONS = (
    "list",
    "read",
    "copy",
    "move",
    "rename",
    "delete",
    "open",
)
_CORS_ORIGIN = FRONTEND_URL

_SESSION_REFRESH = None
_DASHBOARD_STARTED = False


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


def api_root() -> dict[str, Any]:
    """Identify this process as the Python API, not the React window."""

    return {
        "ok": True,
        "service": "jinx-api",
        "frontend": FRONTEND_URL,
        "api": dashboard_url(),
        "message": (
            "This is the Python Jinx API. Open the window at the frontend URL."
        ),
    }


def list_public_capabilities() -> dict[str, Any]:
    store = CapabilityStore()
    items = [public_status(record) for record in store.list_all()]
    return {
        "ok": True,
        "dashboard": dashboard_url(),
        "api": dashboard_url(),
        "frontend": FRONTEND_URL,
        "capabilities": items,
    }


def session_status() -> dict[str, Any]:
    from src import apps_status

    caps = list_public_capabilities()
    return {
        "ok": True,
        "service": "jinx-api",
        "agent_name": AGENT_NAME,
        "frontend": FRONTEND_URL,
        "api": dashboard_url(),
        "dashboard": dashboard_url(),
        "capabilities": caps["capabilities"],
        "computer_actions": list(COMPUTER_ACTIONS),
        "apps": {
            "composio_configured": bool(apps_status.COMPOSIO_MCP_URL),
            "labels": apps_status.configured_app_labels(),
        },
        "voice_only": ["weather", "time", "memory", "research"],
    }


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
    """Serve JSON APIs on localhost. Skip Cloud containers. No HTML UI."""

    global _DASHBOARD_STARTED

    if _DASHBOARD_STARTED:
        return dashboard_url()

    if running_in_container():
        logger.info("[Jinx API] skipped in container")
        return None

    try:
        from aiohttp import web
    except ImportError:
        logger.warning("[Jinx API] aiohttp missing; local API disabled")
        return None

    @web.middleware
    async def cors_middleware(request: Any, handler: Any) -> Any:
        if request.method == "OPTIONS":
            return await _options(request)
        response = await handler(request)
        return (
            _with_cors(response)
            if isinstance(response, web.StreamResponse)
            else response
        )

    app = web.Application(middlewares=[cors_middleware])
    app.router.add_get("/", _root)
    app.router.add_get("/api/status", _get_status)
    app.router.add_get("/api/capabilities", _get_caps)
    app.router.add_post("/api/capabilities", _post_caps)
    app.router.add_post("/api/livekit/token", _post_token)
    app.router.add_post("/livekit/token", _post_token)

    from src.frontend_api import install_frontend_routes

    install_frontend_routes(app)

    app.router.add_options("/api/status", _options)
    app.router.add_options("/api/capabilities", _options)
    app.router.add_options("/api/livekit/token", _options)
    app.router.add_options("/livekit/token", _options)

    runner = web.AppRunner(app)
    await runner.setup()
    port = dashboard_port()
    site = web.TCPSite(runner, DEFAULT_HOST, port)
    try:
        await site.start()
    except OSError as exc:
        logger.error(
            "[Jinx API] port %s busy (%s). Stop any other agent on 8788 "
            "(for example remix-zoey-os) and restart: uv run python src/agent.py dev",
            port,
            exc,
        )
        return None

    url = dashboard_url()
    _DASHBOARD_STARTED = True
    logger.info("[Jinx API] listening at %s (UI is %s)", url, FRONTEND_URL)
    return url


def _with_cors(response: Any) -> Any:
    response.headers["Access-Control-Allow-Origin"] = _CORS_ORIGIN
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    return response


async def _root(request: Any) -> Any:
    from aiohttp import web

    return web.json_response(api_root())


async def _get_status(request: Any) -> Any:
    from aiohttp import web

    return web.json_response(session_status())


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
            logger.warning("[Jinx API] live tool refresh failed", exc_info=True)
    return web.json_response(result, status=status)


async def _post_token(request: Any) -> Any:
    from aiohttp import web

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    result = token_from_request(body)
    status = 200 if result.get("ok") else 400
    return web.json_response(result, status=status)


async def _options(request: Any) -> Any:
    from aiohttp import web

    return _with_cors(web.Response())
