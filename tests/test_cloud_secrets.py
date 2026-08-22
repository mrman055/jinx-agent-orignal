"""Cloud deploys must carry Postgres and speech keys, never LiveKit credentials."""

from __future__ import annotations

import pytest

from src.cloud_secrets import CloudSecretsError, build_secret_list


def _base_env(**extra: str) -> dict[str, str]:
    env = {
        "JINX_DATABASE_URL": "postgresql://jinx:pw@db.example/jinx",
        "DEEPGRAM_API_KEY": "dg-test",
        "GOOGLE_API_KEY": "google-test",
    }
    env.update(extra)
    return env


def test_secret_list_includes_postgres_and_speech_keys():
    listing = build_secret_list(_base_env())
    assert "JINX_DATABASE_URL=postgresql://jinx:pw@db.example/jinx" in listing
    assert "DEEPGRAM_API_KEY=dg-test" in listing
    assert "GOOGLE_API_KEY=google-test" in listing


def test_livekit_credentials_are_not_copied_into_agent_secrets():
    listing = build_secret_list(
        _base_env(
            LIVEKIT_URL="wss://example.livekit.cloud",
            LIVEKIT_API_KEY="key",
            LIVEKIT_API_SECRET="secret",
        )
    )
    assert "LIVEKIT_URL=" not in listing
    assert "LIVEKIT_API_KEY=" not in listing
    assert "LIVEKIT_API_SECRET=" not in listing


def test_cloud_deploy_is_refused_without_postgres():
    env = _base_env()
    del env["JINX_DATABASE_URL"]
    with pytest.raises(CloudSecretsError, match="JINX_DATABASE_URL"):
        build_secret_list(env)


def test_cloud_deploy_is_refused_without_speech_keys():
    env = _base_env()
    del env["DEEPGRAM_API_KEY"]
    with pytest.raises(CloudSecretsError, match="DEEPGRAM_API_KEY"):
        build_secret_list(env)


def test_optional_groq_key_is_included_when_present():
    listing = build_secret_list(_base_env(GROQ_API_KEY="gsk-test"))
    assert "GROQ_API_KEY=gsk-test" in listing


def test_optional_composio_keys_are_included_when_present():
    listing = build_secret_list(
        _base_env(
            COMPOSIO_API_KEY="c-key",
            COMPOSIO_MCP_URL="https://mcp.example",
        )
    )
    assert "COMPOSIO_API_KEY=c-key" in listing
    assert "COMPOSIO_MCP_URL=https://mcp.example" in listing


def test_local_computer_and_home_assistant_are_forced_off():
    listing = build_secret_list(_base_env())
    assert "JINX_COMPUTER_ENABLED=false" in listing
    assert "JINX_HA_ENABLED=false" in listing


def test_comma_in_a_secret_is_rejected():
    with pytest.raises(CloudSecretsError, match="comma"):
        build_secret_list(
            _base_env(JINX_DATABASE_URL="postgresql://jinx:pw,extra@host/jinx")
        )
