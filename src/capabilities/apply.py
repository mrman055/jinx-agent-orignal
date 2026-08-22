"""Apply frontend registrations onto the running Jinx process."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.capabilities.store import CapabilityRecord, CapabilityStore
from src.computer import config as computer_config
from src.devices import config as devices_config
from src.devices.service import reset_device_service_cache
from src.storage.db import running_in_container

logger = logging.getLogger("agent-Jinx_3932")


@dataclass
class AppliedCapability:
    kind: str
    usable: bool
    reason: str = ""


def apply_registration(record: CapabilityRecord) -> AppliedCapability:
    """Turn a saved registration into live config for this process."""

    if record.kind == "computer":
        return _apply_computer(record)
    if record.kind == "home_assistant":
        return _apply_home_assistant(record)
    if record.kind == "background":
        enabled = bool(record.enabled)
        return AppliedCapability(
            kind="background",
            usable=enabled,
            reason="" if enabled else "Background jobs are switched off.",
        )
    return AppliedCapability(
        kind=record.kind, usable=False, reason="Unknown capability."
    )


def bootstrap_capabilities(
    store: CapabilityStore | None = None,
) -> list[AppliedCapability]:
    """Load saved registrations at session start."""

    active = store or CapabilityStore()
    applied: list[AppliedCapability] = []
    for record in active.list_all():
        applied.append(apply_registration(record))
    return applied


def usable(kind: str, store: CapabilityStore | None = None) -> AppliedCapability:
    active = store or CapabilityStore()
    record = active.get(kind)
    if record is None:
        if kind == "background":
            return AppliedCapability(kind=kind, usable=True, reason="")
        if kind == "computer" and computer_config.COMPUTER_ENABLED:
            return AppliedCapability(
                kind=kind, usable=True, reason="Enabled from environment."
            )
        if kind == "home_assistant" and devices_config.HA_ENABLED:
            return AppliedCapability(
                kind=kind, usable=True, reason="Enabled from environment."
            )
        return AppliedCapability(
            kind=kind,
            usable=False,
            reason="Not registered in the Jinx dashboard yet.",
        )
    return apply_registration(record)


def _apply_computer(record: CapabilityRecord) -> AppliedCapability:
    settings = record.settings or {}
    enabled = bool(record.enabled and settings.get("enabled", True))
    paths = [str(item) for item in settings.get("allowed_paths") or []]
    apps = [str(item).lower() for item in settings.get("allowed_apps") or []]

    if running_in_container():
        computer_config.apply_runtime(enabled=False, paths=[], apps=[])
        return AppliedCapability(
            kind="computer",
            usable=False,
            reason=(
                "Computer access is registered, but this Jinx process is in a "
                "Cloud container with no desktop. Run Jinx on this PC "
                "(console or dev) after saving folders in the dashboard."
            ),
        )

    if not enabled:
        computer_config.apply_runtime(enabled=False, paths=paths, apps=apps)
        return AppliedCapability(
            kind="computer",
            usable=False,
            reason="PC access is registered but switched off in the dashboard.",
        )

    if not paths:
        computer_config.apply_runtime(enabled=False, paths=[], apps=apps)
        return AppliedCapability(
            kind="computer",
            usable=False,
            reason="Add at least one allowed folder in the dashboard.",
        )

    max_bytes = settings.get("max_read_bytes")
    computer_config.apply_runtime(
        enabled=True,
        paths=paths,
        apps=apps,
        max_read_bytes=int(max_bytes) if max_bytes else None,
    )
    logger.info("[Jinx Capabilities] computer access enabled roots=%s", len(paths))
    return AppliedCapability(kind="computer", usable=True, reason="")


def _apply_home_assistant(record: CapabilityRecord) -> AppliedCapability:
    settings = record.settings or {}
    enabled = bool(record.enabled and settings.get("enabled", True))
    url = str(settings.get("url") or "").strip()
    token = str(settings.get("token") or "").strip()
    domains = [str(item) for item in settings.get("allowed_domains") or []]

    if not enabled or not url or not token:
        devices_config.apply_runtime(
            enabled=False, url=url, token=token, domains=domains
        )
        reset_device_service_cache()
        return AppliedCapability(
            kind="home_assistant",
            usable=False,
            reason="Home Assistant needs a URL and token saved in the dashboard.",
        )

    devices_config.apply_runtime(enabled=True, url=url, token=token, domains=domains)
    reset_device_service_cache()
    logger.info("[Jinx Capabilities] home assistant enabled")
    return AppliedCapability(kind="home_assistant", usable=True, reason="")
