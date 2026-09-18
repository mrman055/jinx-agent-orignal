"""Voice tool so Jinx can see dashboard registrations without collecting secrets."""

from __future__ import annotations

from livekit.agents import RunContext, function_tool

from src.capabilities.apply import usable
from src.capabilities.catalog import (
    API_URL,
    DASHBOARD_URL,
    public_status,
    spoken_registration_help,
)
from src.capabilities.store import CapabilityStore


class CapabilityToolsMixin:
    """Always-on. Directs Vander to the frontend instead of voice secrets."""

    @function_tool
    async def jinx_capability_status(
        self,
        context: RunContext,
    ) -> str:
        """
        Check which extra capabilities Vander has registered in the Jinx
        dashboard / frontend (PC folders, Home Assistant, background jobs).

        Use this when he asks for computer access, smart-home control, or
        how to enable those. Do not collect paths, tokens, or passwords
        by voice. Tell him to fill the Jinx window, then call this again.
        """

        store = CapabilityStore()
        lines = [
            spoken_registration_help(),
            f"Jinx window: {DASHBOARD_URL}",
            f"Python API: {API_URL}",
            "",
        ]
        for kind, label in (
            ("computer", "PC access"),
            ("home_assistant", "Home Assistant"),
            ("background", "Background jobs"),
        ):
            check = usable(kind, store)
            record = store.get(kind)
            state = "READY" if check.usable else "NOT READY"
            lines.append(f"{label}: {state}")
            if check.reason:
                lines.append(f"  {check.reason}")
            if record is not None:
                settings = public_status(record)["settings"]
                if kind == "computer":
                    paths = settings.get("allowed_paths") or []
                    apps = settings.get("allowed_apps") or []
                    if paths:
                        lines.append("  Folders: " + "; ".join(str(p) for p in paths))
                    if apps:
                        lines.append("  Apps: " + ", ".join(str(a) for a in apps))
                elif kind == "home_assistant" and settings.get("url"):
                    lines.append(f"  URL: {settings.get('url')}")
            lines.append("")
        return "\n".join(lines).strip()
