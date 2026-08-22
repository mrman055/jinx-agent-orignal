"""Spoken TTS pipeline: expressive Cartesia voice, sanitizer, and swaps."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.persona import JINX_INSTRUCTIONS, JINX_PERSONA_CORE, JINX_VOICE_CONTINUITY
from src.voice import (
    DEFAULT_TTS_FALLBACK,
    DEFAULT_TTS_MODEL,
    DEFAULT_TTS_VOICE,
    ELEVENLABS_STABILITY,
    ELEVENLABS_STYLE,
    build_expressive_options,
    build_tts,
    build_tts_extra_kwargs,
    expressive_enabled,
    spoken_for_tts,
    tts_provider,
    tts_supports_expressive,
)


@pytest.fixture
def livekit_creds(monkeypatch):
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "test-secret")
    monkeypatch.delenv("JINX_TTS_MODEL", raising=False)
    monkeypatch.delenv("JINX_TTS_VOICE", raising=False)
    monkeypatch.delenv("JINX_TTS_LANGUAGE", raising=False)
    monkeypatch.delenv("JINX_TTS_FALLBACK", raising=False)
    monkeypatch.delenv("JINX_TTS_EXPRESSIVE", raising=False)
    monkeypatch.delenv("JINX_TTS_SPEED", raising=False)
    monkeypatch.delenv("JINX_TTS_STABILITY", raising=False)
    monkeypatch.delenv("JINX_TTS_STYLE", raising=False)
    monkeypatch.delenv("JINX_TTS_SIMILARITY", raising=False)
    monkeypatch.delenv("JINX_TTS_PREFER_INFERENCE", raising=False)
    monkeypatch.setenv("DEEPGRAM_API_KEY", "dg-test")


def test_spoken_for_tts_strips_markdown_and_urls_so_they_are_not_read_aloud():
    raw = (
        "## Status\n"
        "- **Now playing:** *Night Changes*\n"
        "See https://open.spotify.com/track/abc and [docs](https://example.com).\n"
        "Use `pause` if you want."
    )

    spoken = spoken_for_tts(raw)

    assert "Night Changes" in spoken
    assert "pause" in spoken
    assert "**" not in spoken
    assert "*" not in spoken
    assert "`" not in spoken
    assert "##" not in spoken
    assert "- " not in spoken
    assert "http" not in spoken
    assert "[" not in spoken
    assert "](" not in spoken


def test_spoken_for_tts_keeps_expressive_markup_for_the_tts_engine():
    raw = 'Hmm. <expr type="break" time="300ms"/> Got it.'

    spoken = spoken_for_tts(raw)

    assert '<expr type="break" time="300ms"/>' in spoken
    assert "Hmm." in spoken
    assert "Got it." in spoken


def test_cartesia_and_inworld_support_expressive_markup_deepgram_does_not():
    assert tts_supports_expressive("cartesia/sonic-3") is True
    assert tts_supports_expressive("inworld/inworld-tts-2") is True
    assert tts_supports_expressive("fishaudio/s2.1-pro") is True
    assert tts_supports_expressive("deepgram/aura-2") is False
    assert tts_supports_expressive("elevenlabs/eleven_multilingual_v2") is False


def test_default_model_is_expressive_cartesia_not_retired_aura():
    assert DEFAULT_TTS_MODEL.startswith("cartesia/")
    assert "aura-asteria" not in DEFAULT_TTS_MODEL
    assert tts_provider(DEFAULT_TTS_MODEL) == "cartesia"
    assert DEFAULT_TTS_VOICE
    assert "aura-2" in DEFAULT_TTS_FALLBACK


def test_cartesia_extra_kwargs_leave_emotion_to_expressive_mode(livekit_creds):
    kwargs = build_tts_extra_kwargs("cartesia/sonic-3")

    assert "emotion" not in kwargs
    assert kwargs.get("speed") in {1.0, "normal", None} or isinstance(
        kwargs.get("speed"), float
    )


def test_elevenlabs_extra_kwargs_use_expressive_stability_and_style(livekit_creds):
    kwargs = build_tts_extra_kwargs("elevenlabs/eleven_multilingual_v2")

    assert 0.35 <= kwargs["stability"] <= 0.45
    assert 0.40 <= kwargs["style"] <= 0.60
    assert kwargs["stability"] == ELEVENLABS_STABILITY
    assert kwargs["style"] == ELEVENLABS_STYLE
    assert kwargs["enable_ssml_parsing"] is True


def test_build_tts_defaults_to_andromeda_so_cartesia_429_cannot_mute_her(
    livekit_creds,
):
    tts = build_tts()

    assert tts.model == "aura-2-andromeda-en"
    assert tts.provider == "Deepgram"


def test_build_tts_uses_cartesia_first_only_when_inference_is_preferred(
    livekit_creds, monkeypatch
):
    from livekit.agents.tts import FallbackAdapter

    monkeypatch.setenv("JINX_TTS_PREFER_INFERENCE", "true")
    tts = build_tts()

    assert isinstance(tts, FallbackAdapter)
    primary = tts._tts_instances[0]
    backup = tts._tts_instances[1]
    assert primary._opts.model == "cartesia/sonic-3"
    assert primary._opts.voice == DEFAULT_TTS_VOICE
    assert backup.model == "aura-2-andromeda-en"


def test_build_tts_stays_on_cartesia_without_a_deepgram_key(livekit_creds, monkeypatch):
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)

    tts = build_tts()

    assert tts._opts.model == "cartesia/sonic-3"
    assert tts._opts.voice == DEFAULT_TTS_VOICE


def test_build_tts_honors_model_and_voice_env(livekit_creds, monkeypatch):
    monkeypatch.setenv("JINX_TTS_MODEL", "elevenlabs/eleven_multilingual_v2")
    monkeypatch.setenv("JINX_TTS_VOICE", "cgSgspJ2msm6clMCkdW9")

    tts = build_tts()
    primary = tts._tts_instances[0] if hasattr(tts, "_tts_instances") else tts

    assert primary._opts.model == "elevenlabs/eleven_multilingual_v2"
    assert primary._opts.voice == "cgSgspJ2msm6clMCkdW9"
    assert primary._opts.extra_kwargs["stability"] == ELEVENLABS_STABILITY


def test_expressive_mode_is_off_when_andromeda_is_primary(livekit_creds):
    assert expressive_enabled() is False
    assert build_expressive_options() is False


def test_expressive_mode_is_on_when_cartesia_is_preferred(livekit_creds, monkeypatch):
    monkeypatch.setenv("JINX_TTS_PREFER_INFERENCE", "true")
    assert expressive_enabled() is True
    options = build_expressive_options()
    assert isinstance(options, dict)
    assert "warm" in options["tts_instructions_append"].lower()
    assert options["speech_steering"]["pace"] == "normal"


def test_expressive_mode_stays_off_for_deepgram(livekit_creds, monkeypatch):
    monkeypatch.setenv("JINX_TTS_MODEL", "deepgram/aura-2")

    assert expressive_enabled() is False
    assert build_expressive_options() is False


def test_expressive_mode_can_be_disabled(livekit_creds, monkeypatch):
    monkeypatch.setenv("JINX_TTS_EXPRESSIVE", "false")

    assert expressive_enabled() is False
    assert build_expressive_options() is False


def test_persona_writes_spoken_words_not_markdown():
    spoken_rules = (
        JINX_VOICE_CONTINUITY + JINX_PERSONA_CORE + JINX_INSTRUCTIONS
    ).lower()

    assert "markdown" in spoken_rules
    assert "url" in spoken_rules
    assert any(
        token in spoken_rules for token in ("hmm", "oh,", "ah, gotcha", "gotcha")
    )
    assert "asterisk" in spoken_rules or "bullet" in spoken_rules


def test_agent_session_uses_the_voice_builder():
    from src import agent as agent_mod

    source = Path(agent_mod.__file__).read_text(encoding="utf-8")
    assert "build_tts()" in source
    assert "build_expressive_options()" in source
    assert "aura-asteria-en" not in source
    assert "deepgram.TTS(" not in source
