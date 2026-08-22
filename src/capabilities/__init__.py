"""Jinx capability registration (frontend dashboard + LiveKit RPC)."""

from src.capabilities.apply import (
    AppliedCapability,
    apply_registration,
    bootstrap_capabilities,
    usable,
)
from src.capabilities.catalog import capabilities_session_note, spoken_registration_help
from src.capabilities.ingest import (
    RPC_METHOD,
    ingest_and_apply,
    ingest_attributes,
    ingest_rpc_payload,
)
from src.capabilities.store import CapabilityRecord, CapabilityStore

__all__ = [
    "RPC_METHOD",
    "AppliedCapability",
    "CapabilityRecord",
    "CapabilityStore",
    "apply_registration",
    "bootstrap_capabilities",
    "capabilities_session_note",
    "ingest_and_apply",
    "ingest_attributes",
    "ingest_rpc_payload",
    "spoken_registration_help",
    "usable",
]
