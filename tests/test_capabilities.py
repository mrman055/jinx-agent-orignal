"""Frontend capability registration: Jinx only uses PC/HA after the dashboard saves them."""

from __future__ import annotations

import json

import pytest

import src.computer.config as computer_config
import src.devices.config as devices_config
from src.capabilities.apply import apply_registration, bootstrap_capabilities, usable
from src.capabilities.catalog import CAPABILITY_KINDS, public_status, validate_settings
from src.capabilities.ingest import ingest_attributes, ingest_rpc_payload
from src.capabilities.store import CapabilityStore
from src.tools.registry import COMPANION_TOOL_NAMES, prune_disabled_tools


@pytest.fixture
def cap_store(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "src.capabilities.store.database_path",
        lambda name: tmp_path / name,
    )
    return CapabilityStore()


@pytest.fixture
def isolated_runtime(monkeypatch):
    monkeypatch.setattr(computer_config, "COMPUTER_ENABLED", False)
    monkeypatch.setattr(computer_config, "ALLOWED_PATHS", [])
    monkeypatch.setattr(computer_config, "ALLOWED_APPS", [])
    monkeypatch.setattr(devices_config, "HA_ENABLED", False)
    monkeypatch.setattr(devices_config, "HA_URL", "")
    monkeypatch.setattr(devices_config, "HA_TOKEN", "")
    monkeypatch.setenv("JINX_COMPUTER_ENABLED", "false")
    monkeypatch.setenv("JINX_HA_ENABLED", "false")
    monkeypatch.setattr("src.capabilities.apply.running_in_container", lambda: False)


def test_computer_registration_requires_folders():
    ok, error, _ = validate_settings("computer", {"enabled": True, "allowed_paths": []})
    assert not ok
    assert "folder" in error.lower()


def test_computer_registration_saves_and_enables_local_access(
    cap_store, isolated_runtime, tmp_path
):
    folder = tmp_path / "JinxWorkspace"
    folder.mkdir()

    record = cap_store.save(
        kind="computer",
        enabled=True,
        settings={
            "allowed_paths": [str(folder)],
            "allowed_apps": ["notepad"],
        },
        source="frontend",
    )
    applied = apply_registration(record)

    assert applied.usable is True
    assert computer_config.COMPUTER_ENABLED is True
    assert str(folder.resolve()) in [
        str(__import__("pathlib").Path(p).resolve())
        for p in computer_config.ALLOWED_PATHS
    ]
    assert "notepad" in computer_config.ALLOWED_APPS


def test_home_assistant_token_is_redacted_in_public_status(cap_store, isolated_runtime):
    record = cap_store.save(
        kind="home_assistant",
        enabled=True,
        settings={
            "url": "http://homeassistant.local:8123",
            "token": "super-secret-token",
            "allowed_domains": ["light", "switch"],
        },
        source="frontend",
    )
    status = public_status(record)
    blob = json.dumps(status)
    assert "super-secret-token" not in blob
    assert status["settings"]["token"] == "(saved)"
    assert status["settings"]["url"] == "http://homeassistant.local:8123"


def test_cloud_container_will_not_use_computer_even_if_registered(
    cap_store, isolated_runtime, tmp_path, monkeypatch
):
    folder = tmp_path / "docs"
    folder.mkdir()
    monkeypatch.setattr("src.capabilities.apply.running_in_container", lambda: True)
    record = cap_store.save(
        kind="computer",
        enabled=True,
        settings={"allowed_paths": [str(folder)]},
        source="frontend",
    )
    applied = apply_registration(record)
    assert applied.usable is False
    assert "container" in applied.reason.lower() or "cloud" in applied.reason.lower()
    assert computer_config.COMPUTER_ENABLED is False


def test_ingest_livekit_attributes_registers_computer(
    cap_store, isolated_runtime, tmp_path, monkeypatch
):
    monkeypatch.setattr("src.capabilities.ingest.CapabilityStore", lambda: cap_store)
    folder = tmp_path / "inbox"
    folder.mkdir()
    records = ingest_attributes(
        {
            "jinx.cap.computer": json.dumps(
                {
                    "enabled": True,
                    "allowed_paths": [str(folder)],
                    "allowed_apps": ["calc"],
                }
            )
        }
    )
    assert len(records) == 1
    assert records[0].kind == "computer"
    assert records[0].source == "frontend"
    applied = apply_registration(records[0])
    assert applied.usable is True
    assert "calc" in computer_config.ALLOWED_APPS


def test_ingest_rpc_payload_bundle(cap_store, isolated_runtime, tmp_path, monkeypatch):
    monkeypatch.setattr("src.capabilities.ingest.CapabilityStore", lambda: cap_store)
    folder = tmp_path / "work"
    folder.mkdir()
    records = ingest_rpc_payload(
        json.dumps(
            {
                "computer": {
                    "enabled": True,
                    "allowed_paths": [str(folder)],
                },
                "background": {"enabled": True},
            }
        )
    )
    kinds = {item.kind for item in records}
    assert kinds == {"computer", "background"}


def test_background_needs_no_secrets():
    ok, error, settings = validate_settings("background", {"enabled": True})
    assert ok
    assert error == ""
    assert settings["enabled"] is True


def test_unknown_kind_is_rejected():
    ok, error, _ = validate_settings("webcam", {"enabled": True})
    assert not ok
    assert "unknown" in error.lower()


def test_capability_kinds_cover_pc_and_home():
    assert "computer" in CAPABILITY_KINDS
    assert "home_assistant" in CAPABILITY_KINDS
    assert "background" in CAPABILITY_KINDS


def test_status_copy_sends_vander_to_the_frontend():
    from src.capabilities.catalog import spoken_registration_help

    help_text = spoken_registration_help()
    assert "window" in help_text.lower() or "frontend" in help_text.lower()
    assert "5173" in help_text
    assert "8788" in help_text
    assert "do not" in help_text.lower() or "don't" in help_text.lower()


def test_bootstrap_applies_saved_computer(
    cap_store, isolated_runtime, tmp_path, monkeypatch
):
    folder = tmp_path / "ready"
    folder.mkdir()
    cap_store.save(
        kind="computer",
        enabled=True,
        settings={"allowed_paths": [str(folder)]},
        source="frontend",
    )
    monkeypatch.setattr("src.capabilities.apply.CapabilityStore", lambda: cap_store)
    results = bootstrap_capabilities()
    computer = next(item for item in results if item.kind == "computer")
    assert computer.usable is True
    assert computer_config.COMPUTER_ENABLED is True


@pytest.mark.asyncio
async def test_companion_exposes_capability_status_tool():
    from src.agent import DefaultAgent

    agent = DefaultAgent(greet_on_enter=False)
    names = {
        getattr(tool, "info", None).name
        for tool in agent.tools
        if getattr(tool, "info", None) is not None
    }
    assert "jinx_capability_status" in names
    assert "jinx_capability_status" in COMPANION_TOOL_NAMES


@pytest.mark.asyncio
async def test_registering_computer_puts_tools_back_on_the_agent(
    cap_store, isolated_runtime, tmp_path, monkeypatch
):
    from src.agents import CompanionAgent

    monkeypatch.setattr("src.capabilities.apply.CapabilityStore", lambda: cap_store)
    agent = CompanionAgent(greet_on_enter=False)
    await prune_disabled_tools(agent)
    names = {
        getattr(tool, "info", None).name
        for tool in agent.tools
        if getattr(tool, "info", None) is not None
    }
    assert "jinx_list_directory" not in names

    folder = tmp_path / "live"
    folder.mkdir()
    record = cap_store.save(
        kind="computer",
        enabled=True,
        settings={"allowed_paths": [str(folder)]},
        source="frontend",
    )
    apply_registration(record)
    await prune_disabled_tools(agent)
    names = {
        getattr(tool, "info", None).name
        for tool in agent.tools
        if getattr(tool, "info", None) is not None
    }
    assert "jinx_list_directory" in names


def test_usable_helper_for_unregistered(isolated_runtime):
    check = usable("computer")
    assert check.usable is False
