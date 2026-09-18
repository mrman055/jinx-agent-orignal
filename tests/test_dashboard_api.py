"""Local dashboard APIs the jinx-os window calls."""

from __future__ import annotations

from src.capabilities import dashboard, tokens


def test_token_from_request_dispatches_jinx(monkeypatch):
    captured: dict = {}

    def fake_mint(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "token": "jwt", "agent_name": kwargs["agent_name"]}

    monkeypatch.setattr(tokens, "mint_participant_token", fake_mint)
    result = tokens.token_from_request(
        {"identity": "vander", "name": "Vander", "room": "jinx_voice_room"}
    )
    assert result["ok"] is True
    assert captured["agent_name"] == "Jinx_3932"
    assert captured["room"] == "jinx_voice_room"


def test_session_status_lists_real_computer_actions(monkeypatch):
    monkeypatch.setattr(
        "src.capabilities.dashboard.list_public_capabilities",
        lambda: {"ok": True, "dashboard": "http://127.0.0.1:8788", "capabilities": []},
    )
    monkeypatch.setattr(
        "src.apps_status.configured_app_labels",
        lambda: ["Gmail", "Spotify"],
    )
    monkeypatch.setattr("src.apps_status.COMPOSIO_MCP_URL", "https://example.composio")
    status = dashboard.session_status()
    assert status["ok"] is True
    assert "copy" in status["computer_actions"]
    assert "delete" in status["computer_actions"]
    assert "rename" in status["computer_actions"]
    assert "Gmail" in status["apps"]["labels"]
    assert status["agent_name"] == "Jinx_3932"
    assert "skills" not in status
    assert "automations" not in status


def test_python_api_is_not_the_jinx_window():
    root = dashboard.api_root()
    status = dashboard.session_status()
    assert root["service"] == "jinx-api"
    assert root["frontend"] == "http://127.0.0.1:5173"
    assert root["api"] == "http://127.0.0.1:8788"
    assert status["frontend"] != status["api"]
    assert "text/html" not in str(root).lower()


def test_token_from_request_accepts_helper_fields(monkeypatch):
    captured: dict = {}

    def fake_mint(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "token": "jwt"}

    monkeypatch.setattr(tokens, "mint_participant_token", fake_mint)
    tokens.token_from_request(
        {"helper_id": "vander", "helper_name": "Vander", "room": "voice-abc"}
    )
    assert captured["identity"] == "vander"
    assert captured["name"] == "Vander"
    assert captured["room"] == "voice-abc"


def test_frontend_api_lists_empty_safety_when_no_session():
    from src.frontend_api import safety_audit, safety_pending

    assert safety_pending() == {"ok": True, "pending": []}
    assert safety_audit() == {"ok": True, "audit": []}


def test_frontend_api_user_profile_is_vander():
    from src.frontend_api import user_profile

    profile = user_profile()
    assert profile["ok"] is True
    assert profile["name"] == "Vander"
    assert profile["id"] == "vander"


def test_task_store_list_recent(monkeypatch, tmp_path):
    from src.storage.identity import use_user
    from src.tasks.manager import BackgroundTask, TaskStatus
    from src.tasks.store import TaskStore

    monkeypatch.setenv("JINX_DATA_DIR", str(tmp_path))
    with use_user("vander"):
        store = TaskStore()
        store.save(
            BackgroundTask(
                id="abc123",
                title="Test",
                kind="research",
                status=TaskStatus.COMPLETED,
                created_at="2026-01-01T00:00:00+00:00",
                updated_at="2026-01-01T00:00:01+00:00",
            )
        )
        recent = store.list_recent()
    assert len(recent) == 1
    assert recent[0].id == "abc123"


def test_jinx_helpers_stub_is_single_companion():
    from src.frontend_api import _jinx_helpers

    helpers = _jinx_helpers()
    assert len(helpers) == 1
    assert helpers[0]["name"] == "Jinx"
    assert helpers[0]["color"] == "#FF6D00"


def test_token_from_request_maps_zoey_helper_id(monkeypatch):
    captured: dict = {}

    def fake_mint(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "token": "jwt"}

    monkeypatch.setattr(tokens, "mint_participant_token", fake_mint)
    tokens.token_from_request(
        {"helper_id": "zoey", "helper_name": "Jinx", "room": "voice-abc"}
    )
    assert captured["identity"] == "vander"
    assert captured["name"] == "Jinx"
    assert captured["room"] == "voice-abc"


def test_letter_logo_svg_uses_initial():
    from src.frontend_api import _letter_logo_svg

    svg = _letter_logo_svg("gmail").decode("utf-8")
    assert "G" in svg
    assert "svg" in svg


def test_jinx_os_package_has_no_second_backend():
    import json
    from pathlib import Path

    pkg = json.loads(
        (Path(__file__).resolve().parents[1] / "jinx-os" / "package.json").read_text(
            encoding="utf-8"
        )
    )
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    blob = " ".join(deps)
    assert "livekit-client" in deps
    assert "@google/genai" not in deps
    assert "firebase" not in blob
    assert "firebase-admin" not in deps
    assert "express" not in deps
    assert "livekit-server-sdk" not in deps
