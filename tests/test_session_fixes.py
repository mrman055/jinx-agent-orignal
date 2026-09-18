"""Fixes from the 21 Aug 2026 console session."""

from __future__ import annotations

from src.agent_instructions import (
    APPS_ON_ENTER,
    APPS_ROLE,
    COMPANION_GREET,
    COMPANION_RETURN,
    COMPANION_ROLE,
    RESEARCH_ON_ENTER,
    RESEARCH_ROLE,
)
from src.clarity import looks_like_unclear_speech, rewrite_likely_stt
from src.evals import evaluate_transcript
from src.tools.memory_tools import MemoryToolsMixin


def test_stt_rewrites_copying_and_system_i_spotify():
    assert rewrite_likely_stt("I'm just copying.") == "I'm just chatting."
    assert "access to my Spotify" in rewrite_likely_stt(
        "Do you have a system I Spotify?"
    )
    assert (
        "current hour"
        in rewrite_likely_stt(
            "What is the current order in Ghana, Kumasi right now?"
        ).lower()
    )
    assert "what are you up to" in rewrite_likely_stt("What are you on?").lower()
    assert (
        "currently playing"
        in rewrite_likely_stt("Kindly check what the scar is to be playing.").lower()
    )


def test_cut_off_can_you_is_unclear():
    assert looks_like_unclear_speech("Yeah. I'm I'm already playing something. Can you")
    assert looks_like_unclear_speech("Pagings.")
    assert looks_like_unclear_speech("Can't you check with")
    assert looks_like_unclear_speech("But what did you say earlier that")


def test_normal_talk_is_not_flagged_unclear():
    assert not looks_like_unclear_speech("How are you?")
    assert not looks_like_unclear_speech("I'm doing great.")
    assert not looks_like_unclear_speech("What is the weather in Kumasi, Ghana?")
    assert not looks_like_unclear_speech("You serious?")
    assert not looks_like_unclear_speech("That's all.")
    assert not looks_like_unclear_speech("Try again.")
    assert not looks_like_unclear_speech("Play it")
    assert not looks_like_unclear_speech("What are you up to?")
    assert not looks_like_unclear_speech("What do you use to think of?")
    assert not looks_like_unclear_speech("What do you mean eating gadgets?")
    assert not looks_like_unclear_speech("What the hell?")


def test_companion_does_not_treat_small_talk_as_a_project():
    lowered = " ".join(COMPANION_ROLE.lower().split())
    assert "try again" in lowered
    assert "chatbot" in lowered
    assert "companion" in lowered
    assert "do not use memory tools" in lowered
    assert "answer the request yourself" in lowered
    assert "transfer" in lowered
    assert "looking that up" not in lowered
    assert "project briefing" in lowered
    assert "next step" in lowered
    assert "chat back" in lowered
    assert "what you do" in lowered or "what do you do" in lowered
    assert "jinx_get_weather" in COMPANION_ROLE
    assert "do not transfer" in lowered


def test_apps_play_requests_are_short_and_unconfirmed():
    blob = (APPS_ROLE + APPS_ON_ENTER).lower()
    assert "spotify" in blob
    assert "confirm" in blob
    assert "one short" in blob or "one spoken sentence" in blob
    assert "queue" in blob or "payload" in blob or "api" in blob
    assert "currently playing" in blob or "currently-playing" in blob
    assert "try again" in blob


def test_greeting_does_not_assume_they_have_work():
    lowered = " ".join(COMPANION_GREET.lower().split())
    assert "jinx" in lowered
    assert "good morning" in lowered
    assert "vander" in lowered or "boss" in lowered
    assert "do not introduce" in lowered
    assert "project briefing" in lowered
    returned = COMPANION_RETURN.lower()
    assert "do not greet" in returned or "do not mention modes" in returned
    assert "companion mode" not in returned


def test_research_must_use_weather_tool_instead_of_claiming_it_is_missing():
    assert "jinx_get_weather" in RESEARCH_ROLE
    lowered = RESEARCH_ON_ENTER.lower()
    assert "do not" in lowered
    assert "weather" in lowered or "tool" in lowered
    assert "immediately" in lowered or "latest request" in lowered


def test_companion_must_not_guess_apps_are_disconnected():
    lowered = COMPANION_ROLE.lower()
    assert "not connected" in lowered
    assert "transfer" in lowered
    assert "spotify" in lowered


def test_apps_must_not_treat_tool_errors_as_disconnected():
    blob = (APPS_ROLE + APPS_ON_ENTER).lower()
    assert "tool_failed" in blob or "internal error" in blob
    assert "disconnected" in blob


def test_memory_tools_say_not_to_use_them_on_check_ins():
    recall = MemoryToolsMixin.jinx_recall.__doc__ or ""
    browse = MemoryToolsMixin.jinx_browse_memories.__doc__ or ""
    combined = (recall + browse).lower()
    assert "greeting" in combined or "how are you" in combined


def test_honesty_eval_flags_missing_weather_then_a_successful_lookup():
    findings = evaluate_transcript(
        [
            {"role": "user", "text": "What is the weather in Kumasi, Ghana?"},
            {
                "role": "assistant",
                "text": "I don't currently have access to a live weather lookup tool.",
            },
            {"role": "tool", "text": "Live weather for Kumasi, Ghana:"},
            {
                "role": "assistant",
                "text": "Right now in Kumasi it's around 23 degrees.",
            },
        ]
    )
    assert any(item.check == "honesty" for item in findings)


def test_honesty_eval_flags_disconnected_after_an_internal_error():
    findings = evaluate_transcript(
        [
            {"role": "tool", "text": "An internal error occurred"},
            {
                "role": "assistant",
                "text": "Spotify isn't currently connected to our setup.",
            },
        ]
    )
    assert any(item.check == "honesty" for item in findings)


def test_honesty_eval_flags_disconnected_without_a_tool_check():
    findings = evaluate_transcript(
        [
            {"role": "user", "text": "Do you have access to my Spotify?"},
            {
                "role": "assistant",
                "text": "Spotify isn't currently connected to our setup.",
            },
        ]
    )
    assert any("without checking a tool" in item.detail for item in findings)


def test_eval_flags_truncated_spoken_replies():
    findings = evaluate_transcript(
        [
            {"role": "user", "text": "How are you doing?"},
            {"role": "assistant", "text": "I'"},
        ]
    )
    assert any(item.check == "truncated" for item in findings)


def test_eval_flags_the_same_spoken_line_stuck_on_later_turns():
    line = "It's about 26 degrees in Kumasi, feels like 30."
    findings = evaluate_transcript(
        [
            {"role": "assistant", "text": line},
            {"role": "user", "text": "And what is the current state?"},
            {"role": "assistant", "text": line},
            {"role": "user", "text": "Do you have access to Spotify?"},
            {"role": "assistant", "text": line},
        ]
    )
    assert any(item.check == "stuck_reply" for item in findings)


def test_eval_flags_looping_ask_to_repeat():
    findings = evaluate_transcript(
        [
            {"role": "user", "text": "What are you up to?"},
            {
                "role": "assistant",
                "text": "I didn't catch that clearly. Could you say it again?",
            },
            {"role": "user", "text": "What are you up to?"},
            {
                "role": "assistant",
                "text": "I didn't catch that clearly. Could you say it again?",
            },
            {"role": "user", "text": "What are you up to?"},
            {
                "role": "assistant",
                "text": "I didn't catch that clearly. Could you say it again?",
            },
        ]
    )
    assert any(item.check == "ask_to_repeat_loop" for item in findings)


def test_eval_flags_a_project_briefing_and_a_tool_catalog():
    briefing = evaluate_transcript(
        [
            {"role": "user", "text": "How are you?"},
            {
                "role": "assistant",
                "text": "I'm well. What are you up to—just hanging out, or diving into some projects?",
            },
        ]
    )
    assert any(item.check == "companion_voice" for item in briefing)

    catalog = evaluate_transcript(
        [
            {"role": "user", "text": "What's playing?"},
            {
                "role": "assistant",
                "text": "I can pause, skip, set repeat modes, manage playlists, or look up album tracks.",
            },
        ]
    )
    assert any(item.check == "companion_voice" for item in catalog)


def test_fallback_does_not_stitch_a_partial_sentence(monkeypatch):
    from livekit.agents import llm as livekit_llm

    from src.agent import build_llm

    monkeypatch.delenv("JINX_LLM_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    adapter = build_llm()
    assert isinstance(adapter, livekit_llm.FallbackAdapter)
    assert adapter._retry_on_chunk_sent is False
    fallback = adapter._llm_instances[1]
    assert adapter._llm_instances[0].model == "gemini-3.5-flash"
    assert fallback.model == "gemini-3.7-flash"
    assert "inference" not in type(fallback).__module__


def test_configured_apps_come_from_the_allowlist_not_a_live_ping():
    from src.apps_status import configured_app_labels, connected_apps_context

    labels = configured_app_labels(
        [
            "SPOTIFY_PLAY_MUSIC",
            "GMAIL_SEND_EMAIL",
            "GOOGLE_CALENDAR_EVENTS",
            "GOOGLECALENDAR_FIND_EVENT",
        ]
    )
    assert labels == ["Spotify", "Gmail", "Google Calendar"]
    note = connected_apps_context(["SPOTIFY_PLAY_MUSIC"])
    assert "Spotify" in note
    assert "not connected" in note.lower()


def test_capture_keeps_how_vander_wants_jinx_to_behave():
    from src.capture import EXTRACTION_PROMPT

    lowered = EXTRACTION_PROMPT.lower()
    assert "how the user wants" in lowered
    assert "connected apps" in lowered
