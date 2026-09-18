"""HTTP handlers the JONX frontend calls through the local dashboard API."""

from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timezone
from typing import Any, Callable

from src.proactive.reminders import Reminder, ReminderStatus
from src.proactive.store import ReminderStore
from src.session.registry import get_action_gate, get_reminder_manager, get_task_manager
from src.storage.identity import use_user
from src.tasks.manager import BackgroundTask, TaskStatus
from src.tasks.store import TaskStore

logger = logging.getLogger("agent-Jinx_3932")

DEFAULT_API_USER = os.getenv("JINX_USER_ID", "vander").strip() or "vander"

_LOCAL_USER = {
    "id": "vander",
    "name": "Vander",
    "email": "vander@local",
    "status": "active",
    "is_admin": True,
    "onboarding_complete": True,
    "role": "owner",
    "preferences": {
        "theme": "dark",
        "sound_enabled": True,
        "model": "inference",
        "notifications_enabled": True,
        "locale": "en-US",
    },
    "tool_approval_config": {
        "auto_approve_read": True,
        "require_approval_write": False,
        "tier1_auto": True,
        "tier2_auto": True,
        "tier3_auto": True,
    },
    "consent": {
        "tier3_personalization": True,
        "tier4_adaptive_learning": True,
        "crash_reports": False,
        "ccpa_opt_out": False,
    },
    "usage": {
        "session_token_use": 0,
        "session_token_limit": 999_999_999,
        "monthly_token_use": 0,
        "monthly_token_limit": 999_999_999,
        "storage_used_bytes": 0,
        "storage_limit_bytes": 107_374_182_400,
    },
    "billing_mode": "standard",
    "nav_scopes": ["world", "settings", "integrations", "automations"],
}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _task_dict(task: BackgroundTask) -> dict[str, Any]:
    status = getattr(task.status, "value", str(task.status))
    return {
        "id": task.id,
        "title": task.title,
        "kind": task.kind,
        "status": status,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "result": task.result,
        "error": task.error,
        "progress": task.progress,
        "payload": task.payload or {},
    }


def _reminder_dict(record: Reminder) -> dict[str, Any]:
    status = getattr(record.status, "value", str(record.status))
    return {
        "id": record.id,
        "message": record.message,
        "due_at": record.due_at,
        "status": status,
        "created_at": record.created_at,
        "fired_at": record.fired_at,
        "error": record.error,
    }


def _pending_dict(item: Any) -> dict[str, Any]:
    return {
        "token": item.token,
        "tool_name": item.tool_name,
        "arguments": item.arguments,
        "summary": item.summary,
        "created_at": item.created_at,
    }


def _audit_dict(entry: Any) -> dict[str, Any]:
    return {
        "event": entry.event,
        "tool_name": entry.tool_name,
        "arguments": entry.arguments,
        "timestamp": entry.timestamp,
        "detail": entry.detail,
        "user_id": entry.user_id,
    }


def _local_tokens() -> dict[str, str]:
    token = f"local.{secrets.token_hex(16)}"
    return {"jwt": token, "refresh": token, "refresh_token": token}


def safety_pending() -> dict[str, Any]:
    gate = get_action_gate()
    pending = gate.list_pending() if gate is not None else []
    return {"ok": True, "pending": [_pending_dict(item) for item in pending]}


def safety_audit() -> dict[str, Any]:
    gate = get_action_gate()
    audit = gate.audit_entries() if gate is not None else []
    return {"ok": True, "audit": [_audit_dict(entry) for entry in audit]}


def safety_confirm(body: dict[str, Any]) -> dict[str, Any]:
    token = str(body.get("token") or body.get("confirmation_token") or "").strip()
    if not token:
        return {"ok": False, "error": "token is required"}
    gate = get_action_gate()
    if gate is None:
        return {"ok": False, "error": "No active voice session. Start Talk first."}
    message = gate.confirm(token)
    ok = "couldn't find" not in message.lower()
    return {"ok": ok, "message": message}


def safety_cancel(body: dict[str, Any]) -> dict[str, Any]:
    token = str(body.get("token") or body.get("confirmation_token") or "").strip()
    if not token:
        return {"ok": False, "error": "token is required"}
    gate = get_action_gate()
    if gate is None:
        return {"ok": False, "error": "No active voice session. Start Talk first."}
    message = gate.cancel(token)
    ok = "no pending" not in message.lower()
    return {"ok": ok, "message": message}


def list_tasks() -> dict[str, Any]:
    manager = get_task_manager()
    tasks = (
        manager.list_tasks()
        if manager is not None
        else TaskStore().list_recent()
    )
    return {"ok": True, "tasks": [_task_dict(item) for item in tasks]}


def get_task(task_id: str) -> dict[str, Any]:
    manager = get_task_manager()
    record = manager.get(task_id) if manager is not None else None
    if record is None:
        record = TaskStore().get(task_id)
    if record is None:
        return {"ok": False, "error": f"No task found with id '{task_id}'."}
    return {"ok": True, "task": _task_dict(record)}


async def start_research(body: dict[str, Any]) -> dict[str, Any]:
    query = str(body.get("query") or "").strip()
    if not query:
        return {"ok": False, "error": "query is required"}
    title = str(body.get("title") or f"Research: {query[:60]}").strip()

    async def work() -> str:
        from src.tools.web_ops import search_web

        return await search_web(query)

    manager = get_task_manager()
    if manager is not None:
        record = manager.start(
            title=title,
            kind="research",
            work=work,
            payload={"query": query},
        )
        return {"ok": True, "task": _task_dict(record)}

    now = _utcnow()
    record = BackgroundTask(
        id=secrets.token_hex(4),
        title=title,
        kind="research",
        status=TaskStatus.QUEUED,
        created_at=now,
        updated_at=now,
        progress="Queued (starts on next voice session)",
        payload={"query": query},
    )
    TaskStore().save(record)
    return {
        "ok": True,
        "task": _task_dict(record),
        "message": "Queued. It will run when Jinx is in a live session.",
    }


async def cancel_task(task_id: str) -> dict[str, Any]:
    manager = get_task_manager()
    if manager is not None:
        message = await manager.cancel(task_id)
        ok = "no background task" not in message.lower()
        return {"ok": ok, "message": message}

    store = TaskStore()
    record = store.get(task_id)
    if record is None:
        return {"ok": False, "error": f"No task found with id '{task_id}'."}
    if record.status in {
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    }:
        return {"ok": True, "message": f"Task {task_id} already finished."}
    record.status = TaskStatus.CANCELLED
    record.progress = "Cancelled"
    record.updated_at = _utcnow()
    record.announced = True
    store.save(record)
    return {"ok": True, "message": f"Cancelled task {task_id}."}


def list_reminders() -> dict[str, Any]:
    manager = get_reminder_manager()
    if manager is not None:
        reminders = manager.list_reminders()
    else:
        reminders = ReminderStore().load_pending()
    return {"ok": True, "reminders": [_reminder_dict(item) for item in reminders]}


def schedule_reminder(body: dict[str, Any]) -> dict[str, Any]:
    message = str(body.get("message") or "").strip()
    if not message:
        return {"ok": False, "error": "message is required"}
    delay_seconds = float(body.get("delay_seconds") or 0)
    delay_minutes = float(body.get("delay_minutes") or 0)
    total_delay = delay_seconds + delay_minutes * 60
    if total_delay <= 0:
        total_delay = 60.0

    manager = get_reminder_manager()
    if manager is not None:
        try:
            record = manager.schedule(message=message, delay_seconds=total_delay)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "reminder": _reminder_dict(record)}

    due_at = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() + total_delay,
        tz=timezone.utc,
    ).isoformat()
    reminder_id = ReminderStore().save_raw(message=message, due_at=due_at)
    record = Reminder(
        id=reminder_id,
        message=message,
        due_at=due_at,
        status=ReminderStatus.SCHEDULED,
        created_at=_utcnow(),
    )
    return {
        "ok": True,
        "reminder": _reminder_dict(record),
        "message": "Saved. It will fire during the next live session.",
    }


async def cancel_reminder(reminder_id: str) -> dict[str, Any]:
    manager = get_reminder_manager()
    if manager is not None:
        message = await manager.cancel(reminder_id)
        ok = "no reminder" not in message.lower()
        return {"ok": ok, "message": message}

    store = ReminderStore()
    pending = store.load_pending()
    match = next((item for item in pending if item.id == reminder_id), None)
    if match is None:
        return {"ok": False, "error": f"No reminder found with id '{reminder_id}'."}
    store.update_status(reminder_id, "cancelled")
    return {"ok": True, "message": f"Cancelled reminder {reminder_id}."}


def list_memories(query: dict[str, str]) -> dict[str, Any]:
    from src import memory

    limit = int(query.get("limit") or 50)
    category = query.get("category") or None
    search = query.get("q") or query.get("query") or ""
    if search.strip():
        items = memory.search_memories(
            search.strip(),
            limit=limit,
            category=category,
        )
    elif category:
        items = memory.get_memories_by_category(category, limit=limit)
    else:
        items = memory.get_recent_memories(limit=limit)
    return {"ok": True, "memories": items, "count": len(items)}


def create_memory(body: dict[str, Any]) -> dict[str, Any]:
    from src import memory

    text = str(body.get("memory") or "").strip()
    if not text:
        return {"ok": False, "error": "memory text is required"}
    message = memory.remember(
        text,
        category=str(body.get("category") or "general"),
        importance=int(body.get("importance") or 3),
        ttl_days=body.get("ttl_days"),
        source=str(body.get("source") or "user"),
    )
    return {"ok": True, "message": message}


def delete_memory(memory_id: str) -> dict[str, Any]:
    from src import memory

    try:
        numeric_id = int(memory_id)
    except ValueError:
        return {"ok": False, "error": "memory id must be numeric"}
    deleted = memory.forget_memory(numeric_id)
    return {"ok": deleted, "deleted": deleted}


def review_memory(memory_id: str, body: dict[str, Any]) -> dict[str, Any]:
    from src import memory

    try:
        numeric_id = int(memory_id)
    except ValueError:
        return {"ok": False, "error": "memory id must be numeric"}
    action = str(body.get("action") or "").strip().lower()
    if action in {"keep", "approve"}:
        message = memory.keep_memory(numeric_id)
        return {"ok": True, "message": message}
    if action in {"discard", "reject", "delete"}:
        deleted = memory.discard_inferred_memory(numeric_id)
        return {"ok": deleted, "deleted": deleted}
    return {"ok": False, "error": "action must be keep or discard"}


def set_memory_expiry(memory_id: str, body: dict[str, Any]) -> dict[str, Any]:
    from src import memory

    try:
        numeric_id = int(memory_id)
    except ValueError:
        return {"ok": False, "error": "memory id must be numeric"}
    ttl_days = body.get("ttl_days")
    message = memory.set_memory_expiry(
        numeric_id,
        None if ttl_days is None else int(ttl_days),
    )
    return {"ok": True, "message": message}


def purge_expired_memories() -> dict[str, Any]:
    from src import memory

    removed = memory.purge_expired_memories()
    return {"ok": True, "removed": removed}


def memory_categories() -> dict[str, Any]:
    from src import memory

    return {"ok": True, "categories": memory.list_memory_categories()}


def inferred_memory_count() -> dict[str, Any]:
    from src import memory

    return {"ok": True, "count": memory.count_inferred_memories()}


def livekit_wake() -> dict[str, Any]:
    return {"ok": True, "message": "Jinx Python agent is reachable."}


def auth_refresh(_body: dict[str, Any]) -> dict[str, Any]:
    tokens = _local_tokens()
    return {"ok": True, **tokens}


def auth_logout(_body: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "success": True, "message": "Logged out locally."}


def user_profile() -> dict[str, Any]:
    return {"ok": True, **_LOCAL_USER}


def user_preferences() -> dict[str, Any]:
    return {"ok": True, **_LOCAL_USER["preferences"]}


def user_usage() -> dict[str, Any]:
    return {"ok": True, **_LOCAL_USER["usage"]}


def user_consent() -> dict[str, Any]:
    return {"ok": True, **_LOCAL_USER["consent"]}


def user_tool_approval_config() -> dict[str, Any]:
    return {"ok": True, **_LOCAL_USER["tool_approval_config"]}


def user_notifications() -> dict[str, Any]:
    return {"ok": True, "email": False, "push": False}


async def integrations_catalog_response(_request: Any) -> Any:
    from aiohttp import web

    from src.composio_catalog import fetch_toolkits

    toolkits = await fetch_toolkits()
    return web.json_response({"toolkits": toolkits})


async def integrations_list_response(_request: Any) -> Any:
    from aiohttp import web

    from src.composio_catalog import fetch_connected_integrations

    return web.json_response(await fetch_connected_integrations())


async def integrations_tools_response(request: Any) -> Any:
    from aiohttp import web

    toolkit = request.match_info["toolkit"]
    return web.json_response(
        [
            {
                "name": f"{toolkit}_action",
                "description": f"Execute an action with {toolkit}",
            },
            {
                "name": f"query_{toolkit}",
                "description": f"Fetch records from {toolkit}",
            },
        ]
    )


async def org_data_sources_response(_request: Any) -> Any:
    from aiohttp import web

    return web.json_response({"sources": []})


async def custom_integrations_response(_request: Any) -> Any:
    from aiohttp import web

    return web.json_response([])


def _letter_logo_svg(slug: str) -> bytes:
    letter = (slug[:1] or "A").upper()
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="16" fill="#1c1c24"/>'
        '<text x="50%" y="54%" font-family="system-ui,sans-serif" font-size="28" '
        f'font-weight="700" fill="#ffffff" text-anchor="middle" dominant-baseline="middle">{letter}</text>'
        "</svg>"
    )
    return svg.encode("utf-8")


_logo_cache: dict[str, tuple[bytes, str]] = {}


async def integrations_logo_response(request: Any) -> Any:
    """Same-origin Composio logo proxy the Integrations grid expects."""

    from aiohttp import ClientSession, web

    slug = str(request.match_info.get("toolkit") or "").lower().strip()
    slug = "".join(ch for ch in slug if ch.isalnum() or ch in {"_", "-"})[:80]
    if not slug:
        return web.Response(
            body=_letter_logo_svg("a"),
            content_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    cached = _logo_cache.get(slug)
    if cached:
        body, content_type = cached
        return web.Response(
            body=body,
            content_type=content_type,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    urls = [
        f"https://logos.composio.dev/api/{slug}",
        f"https://cdn.jsdelivr.net/gh/simple-icons/simple-icons/icons/{slug}.svg",
    ]
    body: bytes | None = None
    content_type = "image/svg+xml"
    try:
        async with ClientSession() as session:
            for url in urls:
                try:
                    async with session.get(url, timeout=12) as response:
                        if response.status != 200:
                            continue
                        payload = await response.read()
                        if not payload or len(payload) < 32:
                            continue
                        body = payload
                        content_type = (
                            response.headers.get("Content-Type") or "image/svg+xml"
                        ).split(";")[0]
                        break
                except Exception:
                    continue
    except Exception:
        logger.debug("[Composio] logo fetch failed for %s", slug, exc_info=True)

    if body is None:
        body = _letter_logo_svg(slug)
        content_type = "image/svg+xml"
    else:
        _logo_cache[slug] = (body, content_type)

    return web.Response(
        body=body,
        content_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


async def livekit_swap(_request: Any) -> Any:
    from aiohttp import web

    return web.json_response({"ok": True})


async def composio_connect_response(request: Any) -> Any:
    """Start Composio OAuth for a toolkit (same flow the Express server used)."""

    from aiohttp import web

    from src.composio_catalog import composio_api_key, composio_user_id, fetch_toolkits

    toolkit = str(request.match_info.get("toolkit") or "").lower().strip()
    api_key = composio_api_key()
    if not api_key:
        return web.json_response(
            {
                "error": (
                    "COMPOSIO_API_KEY is not set in .env.local. "
                    "Add it, restart Jinx, then try again."
                )
            },
            status=400,
        )

    catalog = await fetch_toolkits()
    toolkit_config = next((item for item in catalog if item["id"] == toolkit), None)
    if toolkit_config and toolkit_config.get("auth_scheme") == "API_KEY":
        auth_schemes = toolkit_config.get("auth_schemes") or []
        if "OAUTH2" not in auth_schemes:
            return web.json_response({"needs_api_key": True, "toolkit": toolkit})

    headers = {"x-api-key": api_key, "Content-Type": "application/json"}
    callback_url = "http://127.0.0.1:5173/"
    user_id = composio_user_id()

    try:
        from aiohttp import ClientSession
    except ImportError:
        return web.json_response({"error": "aiohttp is required for Composio OAuth."}, status=500)

    auth_config_id = None
    async with ClientSession() as session:
        try:
            async with session.get(
                f"https://backend.composio.dev/api/v3/auth_configs?toolkit_slug={toolkit}",
                headers=headers,
                timeout=15,
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    configs = data if isinstance(data, list) else data.get("items") or data.get("data") or []
                    if configs:
                        auth_config_id = configs[0].get("id")
        except Exception:
            logger.warning("[Composio] auth config lookup failed for %s", toolkit, exc_info=True)

        if not auth_config_id:
            try:
                async with session.post(
                    "https://backend.composio.dev/api/v3/auth_configs",
                    headers=headers,
                    json={
                        "toolkit": {"slug": toolkit},
                        "auth_scheme": "OAUTH2",
                        "use_composio_managed_auth": True,
                    },
                    timeout=15,
                ) as response:
                    if response.status in {200, 201}:
                        created = await response.json()
                        auth_config_id = (
                            created.get("id")
                            or (created.get("auth_config") or {}).get("id")
                            or (created.get("data") or {}).get("id")
                        )
            except Exception:
                logger.warning("[Composio] auth config create failed for %s", toolkit, exc_info=True)

        if not auth_config_id:
            return web.json_response(
                {"error": f"Could not prepare Composio OAuth for '{toolkit}'."},
                status=502,
            )

        try:
            async with session.post(
                "https://backend.composio.dev/api/v3/connected_accounts/link",
                headers=headers,
                json={
                    "auth_config_id": auth_config_id,
                    "user_id": user_id,
                    "callback_url": callback_url,
                },
                timeout=20,
            ) as response:
                body = await response.json()
                if response.status >= 400:
                    return web.json_response(
                        {"error": body.get("error") or f"Composio link failed ({response.status})."},
                        status=response.status,
                    )
                auth_url = (
                    body.get("redirect_url")
                    or body.get("redirectUrl")
                    or body.get("auth_url")
                    or body.get("url")
                )
                if not auth_url:
                    return web.json_response(
                        {"error": "Composio did not return an OAuth URL."},
                        status=502,
                    )
                return web.json_response({"auth_url": auth_url, "url": auth_url})
        except Exception:
            logger.exception("[Composio] OAuth link failed for %s", toolkit)
            return web.json_response({"error": "Composio OAuth link failed."}, status=502)


def stub_disabled(_body: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "error": "This feature is not part of local Python Jinx.",
    }


def onboarding_status() -> dict[str, Any]:
    return {"ok": True, "complete": True, "onboarding_complete": True}


def _jinx_helpers() -> list[dict[str, Any]]:
    now = _utcnow()
    return [
        {
            "id": "hlp_jinx_main",
            "name": "Jinx",
            "role": "Executive Companion",
            "personality": "Sharp, proactive, articulate, and context-aware.",
            "voice_id": "aura-asteria-en",
            "agent_type": "companion",
            "color": "#FF6D00",
            "status": "active",
            "is_active": True,
            "is_orchestrator": True,
            "parent_companion_id": None,
            "capabilities": [
                "web_search",
                "memory_read",
                "memory_write",
                "task_orchestration",
            ],
            "memory_access_scope": "all",
            "created_at": now,
            "updated_at": now,
        }
    ]


def billing_subscription() -> dict[str, Any]:
    return {
        "ok": True,
        "status": "active",
        "plan": "local",
        "billing_mode": "standard",
    }


async def _json_array(_request: Any, payload: list[Any]) -> Any:
    from aiohttp import web

    with use_user(DEFAULT_API_USER):
        return web.json_response(payload)


async def _helpers_list(request: Any) -> Any:
    return await _json_array(request, _jinx_helpers())


async def _helper_get(request: Any) -> Any:
    from aiohttp import web

    helper_id = request.match_info["id"]
    helpers = _jinx_helpers()
    match = next((item for item in helpers if item["id"] == helper_id), helpers[0])
    with use_user(DEFAULT_API_USER):
        return web.json_response(match)


async def _stub_ok_request(_request: Any) -> Any:
    from aiohttp import web

    return web.json_response({"ok": True})


async def _knowledge_graph(_request: Any) -> Any:
    from aiohttp import web

    return web.json_response({"nodes": [], "edges": []})


async def _world_snapshot(_request: Any) -> Any:
    from aiohttp import web

    return web.json_response({})


def onboarding_checklist() -> dict[str, Any]:
    return {"ok": True, "items": []}


async def _empty_list(_request: Any) -> Any:
    return await _json_array(_request, [])


async def _helpers_skills(_request: Any) -> Any:
    return await _json_array(_request, [])


def with_api_user(handler: Callable[..., Any]):
    async def wrapped(request: Any) -> Any:
        from aiohttp import web

        with use_user(DEFAULT_API_USER):
            try:
                body: dict[str, Any] = {}
                if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
                    try:
                        parsed = await request.json()
                        if isinstance(parsed, dict):
                            body = parsed
                    except Exception:
                        body = {}

                if handler is list_memories:
                    payload = handler(dict(request.query))
                elif handler is get_task:
                    payload = handler(request.match_info["id"])
                elif handler is cancel_task or handler is cancel_reminder:
                    payload = await handler(request.match_info["id"])
                elif handler is start_research:
                    payload = await handler(body)
                elif handler in {delete_memory, review_memory, set_memory_expiry}:
                    payload = handler(request.match_info["id"], body)
                elif handler in {
                    safety_confirm,
                    safety_cancel,
                    create_memory,
                    schedule_reminder,
                    auth_refresh,
                    auth_logout,
                    stub_disabled,
                }:
                    payload = handler(body)
                else:
                    payload = handler()

                status = 200 if payload.get("ok", True) else 400
                return web.json_response(payload, status=status)
            except Exception:
                logger.exception("[Jinx API] handler failed: %s", request.path)
                return web.json_response(
                    {"ok": False, "error": "Internal server error."},
                    status=500,
                )

    return wrapped


def install_frontend_routes(app: Any) -> None:
    """Register routes the compiled JONX shell expects."""

    routes: list[tuple[str, str, Callable[..., Any]]] = [
        ("GET", "/api/safety/pending", safety_pending),
        ("GET", "/api/safety/audit", safety_audit),
        ("POST", "/api/safety/confirm", safety_confirm),
        ("POST", "/api/safety/cancel", safety_cancel),
        ("GET", "/api/tasks", list_tasks),
        ("POST", "/api/tasks/research", start_research),
        ("GET", "/api/tasks/{id}", get_task),
        ("POST", "/api/tasks/{id}/cancel", cancel_task),
        ("GET", "/api/reminders", list_reminders),
        ("POST", "/api/reminders", schedule_reminder),
        ("POST", "/api/reminders/{id}/cancel", cancel_reminder),
        ("GET", "/api/memories", list_memories),
        ("POST", "/api/memories", create_memory),
        ("DELETE", "/api/memories/{id}", delete_memory),
        ("POST", "/api/memories/{id}/review", review_memory),
        ("POST", "/api/memories/{id}/expiry", set_memory_expiry),
        ("POST", "/api/memories/purge-expired", purge_expired_memories),
        ("GET", "/api/memories/categories", memory_categories),
        ("GET", "/api/memories/inferred/count", inferred_memory_count),
        ("POST", "/api/livekit/wake", livekit_wake),
        ("POST", "/api/auth/refresh", auth_refresh),
        ("POST", "/api/auth/logout", auth_logout),
        ("GET", "/api/user/profile", user_profile),
        ("PATCH", "/api/user/profile", user_profile),
        ("GET", "/api/user/preferences", user_preferences),
        ("PATCH", "/api/user/preferences", user_preferences),
        ("GET", "/api/user/usage", user_usage),
        ("GET", "/api/user/consent", user_consent),
        ("PATCH", "/api/user/consent", user_consent),
        ("GET", "/api/user/notifications", user_notifications),
        ("PATCH", "/api/user/notifications", user_notifications),
        ("GET", "/api/user/tool-approval-config", user_tool_approval_config),
        ("PATCH", "/api/user/tool-approval-config", user_tool_approval_config),
        ("GET", "/api/onboarding/status", onboarding_status),
        ("GET", "/api/onboarding/checklist", onboarding_checklist),
        ("GET", "/api/billing/subscription", billing_subscription),
        ("POST", "/api/helpers", stub_disabled),
        ("PATCH", "/api/helpers/{id}", stub_disabled),
        ("DELETE", "/api/helpers/{id}", stub_disabled),
        ("POST", "/api/companions", stub_disabled),
        ("PATCH", "/api/companions/{id}", stub_disabled),
        ("DELETE", "/api/companions/{id}", stub_disabled),
        ("POST", "/api/skill-packs", stub_disabled),
        ("POST", "/api/portals/invite", stub_disabled),
        ("POST", "/api/integrations/telegram/setup", stub_disabled),
    ]

    for method, path, route_handler in routes:
        app.router.add_route(method, path, with_api_user(route_handler))

    raw_routes: list[tuple[str, str, Callable[..., Any]]] = [
        ("GET", "/api/integrations", integrations_list_response),
        ("GET", "/api/integrations/catalog", integrations_catalog_response),
        ("GET", "/api/integrations/logo/{toolkit}", integrations_logo_response),
        ("GET", "/api/integrations/{toolkit}/tools", integrations_tools_response),
        ("GET", "/api/integrations/composio/{toolkit}/connect", composio_connect_response),
        ("POST", "/api/integrations/composio/{toolkit}/connect", composio_connect_response),
        ("GET", "/api/org-data/sources", org_data_sources_response),
        ("GET", "/api/custom-integrations", custom_integrations_response),
        ("POST", "/api/livekit/swap", livekit_swap),
        ("GET", "/api/helpers", _helpers_list),
        ("GET", "/api/companions", _helpers_list),
        ("GET", "/api/helpers/{id}", _helper_get),
        ("GET", "/api/companions/{id}", _helper_get),
        ("GET", "/api/helpers/{id}/skills", _helpers_skills),
        ("GET", "/api/world/regions", _empty_list),
        ("GET", "/api/dashboards", _empty_list),
        ("GET", "/api/skill-packs", _empty_list),
        ("GET", "/api/portals", _empty_list),
        ("GET", "/api/portals/pending", _empty_list),
        ("GET", "/api/functions", _empty_list),
        ("GET", "/api/webhook-integrations", _empty_list),
        ("GET", "/api/voices", _empty_list),
        ("GET", "/api/conversations", _empty_list),
        ("GET", "/api/knowledge", _empty_list),
        ("GET", "/api/knowledge/folders", _empty_list),
        ("GET", "/api/knowledge/graph", _knowledge_graph),
        ("GET", "/api/world/snapshot", _world_snapshot),
        ("POST", "/api/onboarding/ensure-jinx", _stub_ok_request),
        ("POST", "/api/onboarding/first-message", _stub_ok_request),
        ("POST", "/api/billing/deactivate-byok", _stub_ok_request),
    ]

    for method, path, route_handler in raw_routes:
        app.router.add_route(method, path, route_handler)
