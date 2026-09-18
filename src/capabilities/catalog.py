"""Capability kinds Vander registers from the Jinx dashboard / frontend."""

from __future__ import annotations

from typing import Any

CAPABILITY_KINDS = frozenset({"computer", "home_assistant", "background"})

API_URL = "http://127.0.0.1:8788"
FRONTEND_URL = "http://127.0.0.1:5173"
DASHBOARD_URL = FRONTEND_URL

_SECRET_KEYS = frozenset({"token", "api_key", "password", "secret"})


def spoken_registration_help() -> str:
    """What Jinx should tell Vander instead of collecting secrets by voice."""

    return (
        "Vander registers PC folders, allowed apps, and Home Assistant in "
        "the Jinx window — sidebar PC, or Settings > PC Access — not by "
        "speaking keys or paths. "
        f"The window is {FRONTEND_URL}. The Python API is {API_URL}. "
        "After he saves PC Access there, Jinx can use those folders. "
        "Do not ask him to dictate tokens, passwords, or full disk paths. "
        "Point him to the PC sidebar button (or Settings > PC Access), "
        "then check jinx_capability_status."
    )


def capabilities_session_note() -> str:
    """Session instruction so Jinx knows registration lives in the frontend."""

    from src.capabilities.apply import usable
    from src.capabilities.store import CapabilityStore

    store = CapabilityStore()
    lines = [
        "\n\nCAPABILITY REGISTRATION",
        spoken_registration_help(),
    ]
    for kind, label in (
        ("computer", "PC access"),
        ("home_assistant", "Home Assistant"),
        ("background", "Background jobs"),
    ):
        check = usable(kind, store)
        state = "ready" if check.usable else "not ready"
        extra = f" {check.reason}" if check.reason else ""
        lines.append(f"- {label}: {state}.{extra}")
    return "\n".join(lines) + "\n"


def validate_settings(
    kind: str, raw: dict[str, Any] | None
) -> tuple[bool, str, dict[str, Any]]:
    """Return (ok, error, cleaned settings)."""

    name = str(kind or "").strip().lower()
    payload = dict(raw or {})
    if name not in CAPABILITY_KINDS:
        return False, f"Unknown capability '{kind}'.", {}

    enabled = _truthy(payload.get("enabled", True))

    if name == "background":
        return (
            True,
            "",
            {"enabled": enabled, "label": str(payload.get("label") or "").strip()},
        )

    if name == "computer":
        paths = _string_list(payload.get("allowed_paths") or payload.get("paths"))
        apps = _string_list(payload.get("allowed_apps") or payload.get("apps"))
        if enabled and not paths:
            return False, "Computer access needs at least one allowed folder.", {}
        settings = {
            "enabled": enabled,
            "allowed_paths": paths,
            "allowed_apps": apps,
        }
        max_bytes = payload.get("max_read_bytes")
        if max_bytes not in (None, ""):
            try:
                settings["max_read_bytes"] = max(1_000, int(max_bytes))
            except (TypeError, ValueError):
                return False, "max_read_bytes must be a number.", {}
        return True, "", settings

    url = str(payload.get("url") or payload.get("ha_url") or "").strip().rstrip("/")
    token = str(payload.get("token") or payload.get("ha_token") or "").strip()
    domains = _string_list(
        payload.get("allowed_domains") or payload.get("domains")
    ) or ["light", "switch", "scene", "climate", "fan", "cover"]
    if enabled and (not url or not token):
        return False, "Home Assistant needs a URL and a long-lived token.", {}
    return (
        True,
        "",
        {
            "enabled": enabled,
            "url": url,
            "token": token,
            "allowed_domains": [item.lower() for item in domains],
        },
    )


def public_status(record: Any) -> dict[str, Any]:
    """JSON-safe status with secrets replaced."""

    settings = redact_settings(getattr(record, "settings", {}) or {})
    return {
        "kind": getattr(record, "kind", ""),
        "enabled": bool(getattr(record, "enabled", False)),
        "source": getattr(record, "source", ""),
        "updated_at": getattr(record, "updated_at", ""),
        "settings": settings,
    }


def redact_settings(settings: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in dict(settings or {}).items():
        if str(key).lower() in _SECRET_KEYS:
            cleaned[key] = "(saved)" if value else ""
        else:
            cleaned[key] = value
    return cleaned


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.replace("\n", ";").replace(",", ";").split(";")
        return [item.strip() for item in parts if item.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []
