"""Phase 6 — location preferences and permissioned computer access tests."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock

import pytest

import src.computer.config as computer_config
import src.computer.ops as computer_ops
import src.computer.paths as computer_paths
import src.location as location
from src.agent import DefaultAgent
from src.persona import JINX_INSTRUCTIONS
from src.safety.gate import ActionGate
from src.safety.policy import RiskLevel, classify_tool_name


@pytest.fixture
def isolated_location(tmp_path, monkeypatch):
    monkeypatch.setattr(location, "DB_PATH", tmp_path / "prefs.db")
    return location


@pytest.fixture
def computer_sandbox(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (allowed / "notes.txt").write_text("hello from jinx", encoding="utf-8")
    (allowed / ".env").write_text("SECRET=1", encoding="utf-8")
    (outside / "secret.txt").write_text("nope", encoding="utf-8")

    monkeypatch.setattr(computer_config, "COMPUTER_ENABLED", True)
    monkeypatch.setattr(
        computer_config,
        "ALLOWED_PATHS",
        [str(allowed.resolve())],
    )
    monkeypatch.setattr(computer_config, "ALLOWED_APPS", ["notepad"])
    monkeypatch.setattr(computer_config, "MAX_READ_BYTES", 10_000)
    return {"allowed": allowed, "outside": outside}


def test_home_location_set_get_clear(isolated_location):
    assert isolated_location.get_home_location() is None

    msg = isolated_location.set_home_location(
        label="Home",
        query="Accra",
        notes="Default weather city",
    )
    assert "saved" in msg.lower()

    home = isolated_location.get_home_location()
    assert home is not None
    assert home["label"] == "Home"
    assert home["query"] == "Accra"

    assert isolated_location.resolve_place("") == "Accra"
    assert isolated_location.resolve_place("London") == "London"

    assert isolated_location.clear_home_location() is True
    assert isolated_location.get_home_location() is None
    assert isolated_location.resolve_place("") == ""


def test_computer_path_allowlist_blocks_escape(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    outside = computer_sandbox["outside"]

    ok = computer_paths.resolve_allowed_path(str(allowed / "notes.txt"))
    assert ok.is_ok
    assert ok.path.name == "notes.txt"

    blocked = computer_paths.resolve_allowed_path(str(outside / "secret.txt"))
    assert not blocked.is_ok
    assert "allowlist" in blocked.error.lower()

    traversal = computer_paths.resolve_allowed_path(
        str(allowed / ".." / "outside" / "secret.txt")
    )
    assert not traversal.is_ok


def test_computer_blocks_sensitive_filenames(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    result = computer_paths.resolve_allowed_path(str(allowed / ".env"))
    assert not result.is_ok
    assert "sensitive" in result.error.lower()


def test_computer_list_and_read(computer_sandbox):
    allowed = computer_sandbox["allowed"]

    listing = computer_ops.list_directory(str(allowed))
    assert "notes.txt" in listing
    assert ".env" not in listing or "blocked" in listing.lower()

    content = computer_ops.read_text_file(str(allowed / "notes.txt"))
    assert "hello from jinx" in content

    denied = computer_ops.read_text_file(
        str(computer_sandbox["outside"] / "secret.txt")
    )
    assert "allowlist" in denied.lower()


def test_computer_disabled_returns_clear_message(monkeypatch, tmp_path):
    monkeypatch.setattr(computer_config, "COMPUTER_ENABLED", False)
    monkeypatch.setattr(computer_config, "ALLOWED_PATHS", [str(tmp_path)])

    msg = computer_ops.list_directory(str(tmp_path))
    assert "not enabled" in msg.lower()


def test_policy_marks_computer_open_and_clear_location_confirm():
    assert classify_tool_name("jinx_list_directory") == RiskLevel.SAFE
    assert classify_tool_name("jinx_read_local_file") == RiskLevel.SAFE
    assert classify_tool_name("jinx_open_local_path") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_open_allowed_app") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_copy_local_path") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_move_local_path") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_delete_local_path") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_rename_local_path") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_clear_home_location") == RiskLevel.CONFIRM


@pytest.mark.asyncio
async def test_companion_location_and_computer_tools(
    isolated_location,
    computer_sandbox,
):
    agent = DefaultAgent(
        instructions=JINX_INSTRUCTIONS,
        greet_on_enter=False,
        action_gate=ActionGate(mode="normal"),
    )
    context = MagicMock()

    save = await agent.jinx_set_home_location(
        context,
        label="Home",
        query="Accra",
    )
    assert "saved" in save.lower()

    got = await agent.jinx_get_home_location(context)
    assert "Accra" in got

    roots = await agent.jinx_list_allowed_computer_roots(context)
    assert (
        "allowed" in roots.lower()
        or str(computer_sandbox["allowed"].resolve()) in roots
    )

    listed = await agent.jinx_list_directory(
        context,
        path=str(computer_sandbox["allowed"]),
    )
    assert "notes.txt" in listed

    blocked = await agent.jinx_open_local_path(
        context,
        path=str(computer_sandbox["allowed"] / "notes.txt"),
    )
    assert "CONFIRMATION_REQUIRED" in blocked


def test_open_path_does_not_claim_success_when_subprocess_fails(
    computer_sandbox, monkeypatch
):
    monkeypatch.setattr(computer_ops.sys, "platform", "linux")

    def failing_run(command, **kwargs):
        return subprocess.CompletedProcess(command, returncode=1, stderr="no handler")

    monkeypatch.setattr(computer_ops.subprocess, "run", failing_run)

    result = computer_ops.open_path(str(computer_sandbox["allowed"] / "notes.txt"))
    assert "opened" not in result.lower()
    assert "couldn't" in result.lower()


def test_open_path_does_not_claim_success_when_windows_refuses(
    computer_sandbox, monkeypatch
):
    monkeypatch.setattr(computer_ops.sys, "platform", "win32")

    def refuse(_path):
        raise OSError("The system cannot find the file specified")

    monkeypatch.setattr(computer_ops.os, "startfile", refuse)

    result = computer_ops.open_path(str(computer_sandbox["allowed"] / "notes.txt"))
    assert "opened" not in result.lower()
    assert "couldn't" in result.lower()


def test_open_path_reports_success_only_when_os_accepts(computer_sandbox, monkeypatch):
    monkeypatch.setattr(computer_ops.sys, "platform", "linux")
    monkeypatch.setattr(
        computer_ops.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, returncode=0),
    )

    result = computer_ops.open_path(str(computer_sandbox["allowed"] / "notes.txt"))
    assert result.lower().startswith("opened")


def test_open_app_does_not_claim_success_when_launch_fails(
    computer_sandbox, monkeypatch
):
    monkeypatch.setattr(computer_ops.sys, "platform", "linux")

    def missing(*args, **kwargs):
        raise FileNotFoundError("notepad")

    monkeypatch.setattr(computer_ops.subprocess, "Popen", missing)

    result = computer_ops.open_allowed_app("notepad")
    assert "opened" not in result.lower()
    assert "couldn't" in result.lower()


def test_open_app_does_not_claim_success_when_process_exits_failed(
    computer_sandbox, monkeypatch
):
    monkeypatch.setattr(computer_ops.sys, "platform", "linux")

    class DeadProcess:
        def wait(self, timeout=None):
            return 127

    monkeypatch.setattr(computer_ops.subprocess, "Popen", lambda *a, **k: DeadProcess())

    result = computer_ops.open_allowed_app("notepad")
    assert "opened" not in result.lower()
    assert "couldn't" in result.lower()


def test_copy_file_within_allowlist(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    dest = allowed / "backup" / "notes.txt"
    dest.parent.mkdir()
    result = computer_ops.copy_path(str(allowed / "notes.txt"), str(dest))
    assert result.lower().startswith("done")
    assert dest.read_text(encoding="utf-8") == "hello from jinx"


def test_copy_to_outside_allowlist_is_blocked(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    outside = computer_sandbox["outside"] / "stolen.txt"
    result = computer_ops.copy_path(str(allowed / "notes.txt"), str(outside))
    assert "allowlist" in result.lower()
    assert not outside.exists()


def test_move_between_two_allowlisted_roots(tmp_path, monkeypatch):
    drive_a = tmp_path / "C_docs"
    drive_b = tmp_path / "D_backup"
    drive_a.mkdir()
    drive_b.mkdir()
    source = drive_a / "report.txt"
    source.write_text("payload", encoding="utf-8")
    monkeypatch.setattr(computer_config, "COMPUTER_ENABLED", True)
    monkeypatch.setattr(
        computer_config,
        "ALLOWED_PATHS",
        [str(drive_a.resolve()), str(drive_b.resolve())],
    )
    dest = drive_b / "report.txt"
    result = computer_ops.move_path(str(source), str(dest))
    assert result.lower().startswith("done")
    assert dest.read_text(encoding="utf-8") == "payload"
    assert not source.exists()


def test_rename_folder_inside_allowlist(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    folder = allowed / "old-name"
    folder.mkdir()
    result = computer_ops.rename_path(str(folder), "new-name")
    assert result.lower().startswith("done")
    assert (allowed / "new-name").is_dir()
    assert not folder.exists()


def test_delete_file_inside_allowlist(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    target = allowed / "notes.txt"
    result = computer_ops.delete_path(str(target))
    assert result.lower().startswith("done")
    assert not target.exists()


def test_delete_sensitive_env_is_blocked(computer_sandbox):
    allowed = computer_sandbox["allowed"]
    result = computer_ops.delete_path(str(allowed / ".env"))
    assert "sensitive" in result.lower() or "blocked" in result.lower()
    assert (allowed / ".env").exists()
