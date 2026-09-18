"""Phase 10 — prompt size, tool surface, and LLM resilience."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.agents import AppsAgent, CompanionAgent, ResearchAgent
from src.computer import config as computer_config
from src.devices import config as devices_config
from src.persona import JINX_INSTRUCTIONS, JINX_PERSONA_CORE


def tool_names(agent) -> set[str]:
    names = set()
    for tool in agent.tools:
        info = getattr(tool, "info", None)
        if info is not None and getattr(info, "name", None):
            names.add(info.name)
    return names


def _reload_feature_config() -> None:
    computer_config.reload_from_environ()
    devices_config.reload_from_environ()


@pytest.fixture
def all_features_off(monkeypatch):
    monkeypatch.delenv("JINX_COMPUTER_ENABLED", raising=False)
    monkeypatch.delenv("JINX_HA_ENABLED", raising=False)
    _reload_feature_config()
    yield
    _reload_feature_config()


@pytest.fixture
def all_features_on(monkeypatch, tmp_path):
    monkeypatch.setenv("JINX_COMPUTER_ENABLED", "true")
    monkeypatch.setenv("JINX_ALLOWED_PATHS", str(tmp_path))
    monkeypatch.setenv("JINX_HA_ENABLED", "true")
    monkeypatch.setenv("JINX_HA_URL", "http://localhost:8123")
    monkeypatch.setenv("JINX_HA_TOKEN", "token")
    _reload_feature_config()
    yield
    _reload_feature_config()


def surviving_tool_names(agent) -> set[str]:
    """Tool names left after feature pruning, as the model would see them."""

    from src.tools.registry import enabled_tools

    names = set()
    for tool in enabled_tools(agent.tools):
        info = getattr(tool, "info", None)
        if info is not None and getattr(info, "name", None):
            names.add(info.name)
    return names


# --------------------------------------------------------------------------
# Prompt size
# --------------------------------------------------------------------------


def test_persona_core_is_much_smaller_than_the_full_persona():
    assert len(JINX_PERSONA_CORE) < len(JINX_INSTRUCTIONS) / 2


def test_persona_core_keeps_identity_and_voice_rules():
    lowered = JINX_PERSONA_CORE.lower()
    assert "jinx" in lowered
    # Specialists still speak aloud, so TTS-shaping rules must survive.
    assert "voice" in lowered or "spoken" in lowered


def test_specialists_do_not_carry_the_full_persona():
    """Research and Apps only need Jinx's voice, not the whole rulebook."""

    research = ResearchAgent()
    apps = AppsAgent()

    assert JINX_INSTRUCTIONS not in research.instructions
    assert JINX_INSTRUCTIONS not in apps.instructions
    assert JINX_PERSONA_CORE in research.instructions
    assert JINX_PERSONA_CORE in apps.instructions


def test_moved_guidance_reaches_the_agent_that_needs_it():
    """Sections cut from the shared persona must survive on the specialists."""

    research = ResearchAgent().instructions
    apps = AppsAgent().instructions

    assert "SOURCE QUALITY" in research
    assert "WEB RESEARCH" in research
    assert "REAL-TIME INTELLIGENCE" in research
    assert "CONNECTED APPLICATIONS" in apps


def test_companion_sheds_guidance_it_delegates_away():
    """Companion transfers research and app work, so it need not carry them."""

    companion = CompanionAgent(greet_on_enter=False).instructions

    assert "SOURCE QUALITY" not in companion
    assert "CONNECTED APPLICATIONS" not in companion


def test_safety_rules_still_reach_every_agent():
    for instructions in (
        CompanionAgent(greet_on_enter=False).instructions,
        ResearchAgent().instructions,
        AppsAgent().instructions,
    ):
        assert "SAFETY AND CONFIRMATION" in instructions


def test_specialist_prompts_are_substantially_shorter_than_companion():
    companion = CompanionAgent(greet_on_enter=False)
    research = ResearchAgent()

    assert len(research.instructions) < len(companion.instructions) * 0.6


def test_companion_keeps_the_full_persona():
    companion = CompanionAgent(greet_on_enter=False)
    assert JINX_INSTRUCTIONS in companion.instructions
    assert "PROJECT CONTINUITY" not in companion.instructions
    assert "SAME PERSON" in companion.instructions


def test_every_agent_keeps_one_companion_voice():
    from src.persona import JINX_VOICE_CONTINUITY

    for agent in (
        CompanionAgent(greet_on_enter=False),
        ResearchAgent(),
        AppsAgent(),
    ):
        assert "SAME PERSON" in agent.instructions
        assert (
            "Never announce a mode" in agent.instructions
            or "never announce a mode" in agent.instructions.lower()
        )
        assert (
            JINX_VOICE_CONTINUITY.strip()[:20] in agent.instructions
            or "SAME PERSON" in agent.instructions
        )


def test_prompts_never_name_a_tool_that_does_not_exist():
    """Instructions that reference retired tools make Jinx call dead names."""

    import re

    from src import agent_instructions

    real = tool_names(CompanionAgent(greet_on_enter=False))
    real |= tool_names(ResearchAgent())
    real |= tool_names(AppsAgent())

    prompt_text = "\n".join(
        [
            JINX_INSTRUCTIONS,
            JINX_PERSONA_CORE,
            agent_instructions.SAFETY_INSTRUCTIONS,
            agent_instructions.COMPANION_ROLE,
            agent_instructions.RESEARCH_ROLE,
            agent_instructions.APPS_ROLE,
        ]
    )

    mentioned = set(re.findall(r"\bjinx_[a-z_]+\b", prompt_text))
    missing = sorted(mentioned - real)

    assert missing == [], f"Prompts reference non-existent tools: {missing}"


# --------------------------------------------------------------------------
# Tool surface
# --------------------------------------------------------------------------


def test_memory_tools_are_consolidated():
    companion = CompanionAgent(greet_on_enter=False)
    names = tool_names(companion)

    assert "jinx_recall" in names
    assert "jinx_browse_memories" in names

    # Folded into jinx_recall / jinx_browse_memories.
    for retired in (
        "jinx_auto_recall",
        "jinx_recent_memories",
        "jinx_important_memories",
        "jinx_memories_by_category",
        "jinx_list_memory_categories",
    ):
        assert retired not in names, f"{retired} should no longer be registered"


def test_disabled_features_cost_no_tools(all_features_off):
    """Tools for switched-off features must not reach the model at all."""

    names = surviving_tool_names(CompanionAgent(greet_on_enter=False))

    assert "jinx_list_directory" not in names
    assert "jinx_read_local_file" not in names
    assert "jinx_open_allowed_app" not in names
    assert "jinx_copy_local_path" not in names
    assert "jinx_delete_local_path" not in names
    assert "jinx_list_devices" not in names
    assert "jinx_call_device_service" not in names


def test_enabled_features_expose_their_tools(all_features_on):
    names = surviving_tool_names(CompanionAgent(greet_on_enter=False))

    assert "jinx_list_directory" in names
    assert "jinx_open_allowed_app" in names
    assert "jinx_copy_local_path" in names
    assert "jinx_delete_local_path" in names
    assert "jinx_list_devices" in names


def test_apps_agent_also_prunes_disabled_devices(all_features_off):
    assert "jinx_call_device_service" not in surviving_tool_names(AppsAgent())


@pytest.mark.asyncio
async def test_on_enter_applies_pruning_to_the_live_agent(all_features_off):
    """The filter must actually be applied, not just available."""

    from src.tools.registry import prune_disabled_tools

    agent = CompanionAgent(greet_on_enter=False)
    before = len(tool_names(agent))

    await prune_disabled_tools(agent)

    after = tool_names(agent)
    assert len(after) < before
    assert "jinx_list_directory" not in after


def test_companion_tool_surface_is_meaningfully_smaller(all_features_off):
    """Phase 9 measured 34 tools on Companion in this same configuration."""

    assert len(surviving_tool_names(CompanionAgent(greet_on_enter=False))) <= 26


def test_core_conversation_tools_survive_pruning(all_features_off):
    names = surviving_tool_names(CompanionAgent(greet_on_enter=False))

    for essential in (
        "jinx_recall",
        "jinx_remember",
        "jinx_review_memory",
        "jinx_forget",
        "jinx_confirm_pending_action",
        "jinx_capability_status",
        "transfer_to_research",
        "transfer_to_apps",
    ):
        assert essential in names, essential


# --------------------------------------------------------------------------
# Consolidated memory tools still work
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_browse_memories_covers_recent_important_and_category(
    tmp_path, monkeypatch
):
    from src import memory

    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "browse.db")

    agent = CompanionAgent(greet_on_enter=False)
    context = MagicMock()

    await agent.jinx_remember(
        context, memory="ships code on Fridays", category="fact", importance=5
    )
    await agent.jinx_remember(
        context, memory="prefers dark roast", category="preference", importance=2
    )

    recent = await agent.jinx_browse_memories(context, scope="recent")
    assert "dark roast" in recent

    important = await agent.jinx_browse_memories(context, scope="important")
    assert "Fridays" in important
    assert "dark roast" not in important

    by_category = await agent.jinx_browse_memories(
        context, scope="category", category="preference"
    )
    assert "dark roast" in by_category
    assert "Fridays" not in by_category


@pytest.mark.asyncio
async def test_browse_memories_rejects_an_unknown_scope(tmp_path, monkeypatch):
    from src import memory

    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "browse2.db")

    agent = CompanionAgent(greet_on_enter=False)
    result = await agent.jinx_browse_memories(MagicMock(), scope="sideways")

    assert "recent" in result.lower()


# --------------------------------------------------------------------------
# LLM resilience
# --------------------------------------------------------------------------


def test_preemptive_llm_runs_but_tts_waits_for_the_turn():
    """Preemptive TTS started a draft then threw it away, which sounded like stutter."""

    from src.agent import build_turn_handling

    handling = build_turn_handling()
    preemptive = handling.get("preemptive_generation") or {}
    assert preemptive.get("enabled") is True
    assert preemptive.get("preemptive_tts") is False
    endpointing = handling.get("endpointing") or {}
    assert endpointing.get("mode") == "dynamic"
    assert endpointing.get("min_delay") == 0.5
    assert endpointing.get("max_delay") == 3.0


def test_interruptions_stay_on_but_ignore_empty_speaker_echo():
    """Empty STT echo paused Jinx for 2s. One word like Stop. must still barge-in."""

    from src.agent import (
        INTERRUPTION_MIN_DURATION_S,
        INTERRUPTION_MIN_WORDS,
        build_turn_handling,
        transcript_meets_interruption_gate,
    )

    handling = build_turn_handling()
    interruption = handling.get("interruption") or {}
    assert interruption.get("enabled") is not False
    assert interruption.get("resume_false_interruption") is not False
    assert interruption.get("min_words") == INTERRUPTION_MIN_WORDS == 1
    assert interruption.get("min_duration") == INTERRUPTION_MIN_DURATION_S == 0.85
    assert interruption.get("false_interruption_timeout") == 1.5

    assert not transcript_meets_interruption_gate("")
    assert transcript_meets_interruption_gate("Stop.")
    assert transcript_meets_interruption_gate("Wait.")
    assert transcript_meets_interruption_gate("Jinx, stop.")
    assert transcript_meets_interruption_gate(
        "Jinx check my last Gmail instead of reading that."
    )


def test_primary_llm_uses_supported_thinking_level(monkeypatch):
    from src.agent import PRIMARY_LLM_MODEL, build_llm

    monkeypatch.delenv("JINX_LLM_PRIMARY_MODEL", raising=False)
    monkeypatch.setenv("JINX_LLM_FALLBACK_MODEL", "")
    primary = build_llm()
    assert PRIMARY_LLM_MODEL == "gemini-3.5-flash"
    assert primary.model == "gemini-3.5-flash"
    assert primary._opts.thinking_config == {"thinking_level": "low"}
    assert "thinking_budget" not in primary._opts.thinking_config


def test_primary_llm_honors_env_override(monkeypatch):
    from src.agent import build_llm

    monkeypatch.setenv("JINX_LLM_PRIMARY_MODEL", "gemini-2.0-flash")
    monkeypatch.setenv("JINX_LLM_FALLBACK_MODEL", "")
    primary = build_llm()
    assert primary.model == "gemini-2.0-flash"
    from livekit.agents.types import NOT_GIVEN

    assert primary._opts.thinking_config in (None, NOT_GIVEN, {})


def test_llm_fallback_defaults_to_gemini_37_without_groq(monkeypatch):
    from livekit.agents import llm as livekit_llm

    from src.agent import LLM_ATTEMPT_TIMEOUT_SECONDS, build_llm

    monkeypatch.delenv("JINX_LLM_PRIMARY_MODEL", raising=False)
    monkeypatch.delenv("JINX_LLM_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("JINX_GROQ_MODEL", raising=False)
    adapter = build_llm()
    assert isinstance(adapter, livekit_llm.FallbackAdapter)
    assert adapter._llm_instances[0].model == "gemini-3.5-flash"
    fallback = adapter._llm_instances[1]
    assert fallback.model == "gemini-3.7-flash"
    assert adapter._retry_on_chunk_sent is False
    assert adapter._attempt_timeout >= 10
    assert LLM_ATTEMPT_TIMEOUT_SECONDS >= 10


def test_llm_fallback_appends_groq_when_key_is_set(monkeypatch):
    from livekit.agents import llm as livekit_llm

    from src.agent import build_llm

    monkeypatch.delenv("JINX_LLM_PRIMARY_MODEL", raising=False)
    monkeypatch.delenv("JINX_LLM_FALLBACK_MODEL", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    monkeypatch.setenv("JINX_USE_GROQ", "true")
    monkeypatch.delenv("JINX_GROQ_MODEL", raising=False)
    monkeypatch.delenv("JINX_LLM_PREFER_GROQ", raising=False)
    adapter = build_llm()
    assert isinstance(adapter, livekit_llm.FallbackAdapter)
    assert adapter._llm_instances[0].model == "gemini-3.5-flash"
    assert adapter._llm_instances[1].model == "gemini-3.7-flash"
    groq = adapter._llm_instances[2]
    assert "groq" in type(groq).__module__
    assert "gpt-oss-120b" in str(getattr(groq, "model", ""))


def test_llm_prefer_groq_puts_groq_first(monkeypatch):
    from livekit.agents import llm as livekit_llm

    from src.agent import build_llm

    monkeypatch.delenv("JINX_LLM_PRIMARY_MODEL", raising=False)
    monkeypatch.delenv("JINX_LLM_FALLBACK_MODEL", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    monkeypatch.setenv("JINX_USE_GROQ", "true")
    monkeypatch.setenv("JINX_LLM_PREFER_GROQ", "true")
    adapter = build_llm()
    assert isinstance(adapter, livekit_llm.FallbackAdapter)
    assert "groq" in type(adapter._llm_instances[0]).__module__
    assert adapter._llm_instances[1].model == "gemini-3.5-flash"

def test_llm_fallback_can_use_livekit_inference_when_asked(monkeypatch):
    from livekit.agents import llm as livekit_llm

    from src.agent import build_llm

    monkeypatch.setenv("JINX_LLM_FALLBACK_MODEL", "openai/gpt-4o-mini")
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "test-secret")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    adapter = build_llm()
    assert isinstance(adapter, livekit_llm.FallbackAdapter)
    fallback = adapter._llm_instances[1]
    assert "gpt-4o-mini" in str(getattr(fallback, "model", ""))
    assert "google" not in type(fallback).__module__


def test_fallback_can_be_disabled(monkeypatch):
    from livekit.agents import llm as livekit_llm

    from src.agent import build_llm

    monkeypatch.setenv("JINX_LLM_FALLBACK_MODEL", "")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    assert not isinstance(build_llm(), livekit_llm.FallbackAdapter)
