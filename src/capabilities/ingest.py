"""Accept capability JSON from LiveKit attributes or frontend RPC."""

from __future__ import annotations

import json
import logging
from typing import Any

from src.capabilities.apply import AppliedCapability, apply_registration
from src.capabilities.catalog import CAPABILITY_KINDS, validate_settings
from src.capabilities.store import CapabilityRecord, CapabilityStore

logger = logging.getLogger("agent-Jinx_3932")

ATTRIBUTE_PREFIX = "jinx.cap."
RPC_METHOD = "jinx.registerCapability"


def ingest_attributes(attributes: dict[str, str] | None) -> list[CapabilityRecord]:
    """Read jinx.cap.<kind> participant attributes written by the frontend."""

    records: list[CapabilityRecord] = []
    for key, raw in dict(attributes or {}).items():
        if not key.startswith(ATTRIBUTE_PREFIX):
            continue
        kind = key[len(ATTRIBUTE_PREFIX) :].strip().lower()
        if kind == "bundle":
            records.extend(ingest_rpc_payload(raw))
            continue
        record = _save_kind(kind, raw, source="frontend")
        if record is not None:
            records.append(record)
    return records


def ingest_rpc_payload(payload: str | dict[str, Any] | None) -> list[CapabilityRecord]:
    """Accept one capability or a bundle of them from RPC / HTTP."""

    data = _as_mapping(payload)
    if not data:
        return []

    if "kind" in data:
        record = _save_kind(str(data.get("kind")), data, source="frontend")
        return [record] if record is not None else []

    records: list[CapabilityRecord] = []
    for kind, body in data.items():
        if str(kind).lower() not in CAPABILITY_KINDS:
            continue
        record = _save_kind(str(kind), body, source="frontend")
        if record is not None:
            records.append(record)
    return records


def ingest_and_apply(payload: str | dict[str, Any] | None) -> list[AppliedCapability]:
    return [apply_registration(record) for record in ingest_rpc_payload(payload)]


def _save_kind(kind: str, raw: Any, *, source: str) -> CapabilityRecord | None:
    mapping = _as_mapping(raw)
    if mapping is None and isinstance(raw, str):
        mapping = _as_mapping(raw)
    if mapping is None:
        logger.warning("[Jinx Capabilities] ignored invalid payload for %s", kind)
        return None
    if str(kind).lower() == "home_assistant":
        mapping = _keep_existing_token(mapping)
    ok, error, settings = validate_settings(kind, mapping)
    if not ok:
        logger.warning("[Jinx Capabilities] rejected %s: %s", kind, error)
        return None
    enabled = bool(settings.get("enabled", True))
    return CapabilityStore().save(
        kind=kind,
        enabled=enabled,
        settings=settings,
        source=source,
    )


def _as_mapping(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _keep_existing_token(mapping: dict[str, Any]) -> dict[str, Any]:
    token = str(mapping.get("token") or mapping.get("ha_token") or "").strip()
    if token and token != "(saved)":
        return mapping
    existing = CapabilityStore().get("home_assistant")
    if existing is None:
        return mapping
    saved = str((existing.settings or {}).get("token") or "").strip()
    if not saved:
        return mapping
    merged = dict(mapping)
    merged["token"] = saved
    return merged
