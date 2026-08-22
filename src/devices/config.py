"""Environment configuration for smart-home device adapters."""

from __future__ import annotations

import os


def _truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _split_csv(raw: str | None) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(
        part.strip().lower()
        for part in raw.replace(";", ",").split(",")
        if part.strip()
    )


HA_ENABLED = _truthy(os.getenv("JINX_HA_ENABLED", "false"))
HA_URL = (os.getenv("JINX_HA_URL") or "").rstrip("/")
HA_TOKEN = (os.getenv("JINX_HA_TOKEN") or "").strip()
HA_ALLOWED_DOMAINS = _split_csv(
    os.getenv("JINX_HA_ALLOWED_DOMAINS", "light,switch,scene,climate,fan,cover")
)


def apply_runtime(
    *,
    enabled: bool,
    url: str,
    token: str,
    domains: list[str] | None = None,
) -> None:
    """Apply frontend/dashboard Home Assistant registration."""

    global HA_ENABLED, HA_URL, HA_TOKEN, HA_ALLOWED_DOMAINS

    HA_ENABLED = bool(enabled)
    HA_URL = (url or "").rstrip("/")
    HA_TOKEN = (token or "").strip()
    if domains:
        HA_ALLOWED_DOMAINS = frozenset(
            part.strip().lower() for part in domains if str(part).strip()
        )


def reload_from_environ() -> None:
    apply_runtime(
        enabled=_truthy(os.getenv("JINX_HA_ENABLED", "false")),
        url=os.getenv("JINX_HA_URL") or "",
        token=os.getenv("JINX_HA_TOKEN") or "",
        domains=list(
            _split_csv(
                os.getenv(
                    "JINX_HA_ALLOWED_DOMAINS",
                    "light,switch,scene,climate,fan,cover",
                )
            )
        ),
    )
