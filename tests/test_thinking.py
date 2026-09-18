"""Simple vs medium vs deep turns, and ask-to-repeat on bad STT."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.agent_instructions import COMPANION_ROLE, RESEARCH_ROLE
from src.agents import AppsAgent, CompanionAgent, ResearchAgent
from src.agents.turn_policy import TurnPolicyMixin, llm_call_for_plan
from src.clarity import looks_like_unclear_speech
from src.thinking import (
    ASK_TO_REPEAT,
    apply_thinking_config,
    classify_turn_depth,
    plan_turn,
    thinking_level_for,
)


def test_filler_and_one_word_fragments_are_unclear():
    assert looks_like_unclear_speech("Just")
    assert looks_like_unclear_speech("Um")
    assert looks_like_unclear_speech("Pagings.")
    assert looks_like_unclear_speech("Can't you check with")


def test_garbled_play_request_is_unclear():
    assert looks_like_unclear_speech("Can you play the current stroke on playing?")


def test_clear_social_and_app_requests_are_not_unclear():
    assert not looks_like_unclear_speech("Hey, James. How are you doing?")
    assert not looks_like_unclear_speech("I'm doing great.")
    assert not looks_like_unclear_speech("Do you have access to my Spotify")
    assert not looks_like_unclear_speech("What is my last Gmail I received?")
    assert not looks_like_unclear_speech("Summarize that for me.")
    assert not looks_like_unclear_speech("Play Bohemian Rhapsody")


def test_copying_is_rewritten_to_chatting_not_treated_as_unclear():
    plan = plan_turn("I'm just copying.")
    assert plan.canned_reply is None
    assert plan.depth == "simple"
    plan = plan_turn("Hey, how are you doing?")
    assert plan.depth == "simple"
    assert plan.thinking_level == "low"
    assert plan.use_tools is False
    assert plan.canned_reply is None

    call = llm_call_for_plan(plan, tools=["fake-tool"])
    assert call.tools == []
    assert call.tool_choice == "none"
    assert call.canned_reply is None
    assert call.extra_kwargs["thinking_config"]["thinking_level"] == "low"


def test_medium_app_and_lookup_turns_keep_tools_with_light_thinking():
    for text in (
        "Do you have access to my Spotify",
        "What is the weather in Kumasi, Ghana?",
        "What is my last Gmail I received?",
        "Remember that I ship code on Fridays",
        "Do you know the current track playing?",
        "Do you have a system I Spotify?",
    ):
        plan = plan_turn(text)
        assert plan.depth == "medium", text
        assert plan.thinking_level == "low"
        assert plan.use_tools is True


def test_deep_turns_keep_tools_but_stay_on_low_thinking_for_live_voice():
    for text in (
        "Summarize that for me.",
        "Research the tradeoffs and explain them in detail.",
        "Compare these approaches and recommend one.",
    ):
        plan = plan_turn(text)
        assert plan.depth == "deep", text
        assert thinking_level_for(plan.depth) == "low"
        assert plan.thinking_level == "low"
        assert plan.use_tools is True


def test_live_conversation_never_uses_medium_or_high_thinking():
    from src.thinking import LIVE_VOICE_THINKING_LEVEL, extra_kwargs_for

    for text in (
        "Hey, how are you doing?",
        "What is my last Gmail I received?",
        "Summarize that for me.",
    ):
        plan = plan_turn(text)
        assert plan.thinking_level == LIVE_VOICE_THINKING_LEVEL, text
        kwargs = extra_kwargs_for(plan.thinking_level)
        assert kwargs["thinking_config"] == {"thinking_level": "low"}
        assert "thinking_budget" not in kwargs["thinking_config"]


def test_gemini_20_flash_skips_thinking_level():
    from src.thinking import (
        live_voice_thinking_config,
        model_supports_thinking_level,
        thinking_config_for,
    )

    assert model_supports_thinking_level("gemini-3.5-flash") is True
    assert model_supports_thinking_level("gemini-2.0-flash") is False
    assert live_voice_thinking_config("gemini-2.0-flash") is None
    assert thinking_config_for("low", model="gemini-2.0-flash") is None
    assert thinking_config_for("low", model="gemini-3.5-flash") == {
        "thinking_level": "low"
    }


def test_background_thinking_is_medium_not_live_voice():
    from src.thinking import (
        BACKGROUND_THINKING_LEVEL,
        LIVE_VOICE_THINKING_LEVEL,
        VALID_THINKING_LEVELS,
        background_thinking_config,
    )

    assert BACKGROUND_THINKING_LEVEL in {"medium", "high"}
    assert BACKGROUND_THINKING_LEVEL != LIVE_VOICE_THINKING_LEVEL
    assert VALID_THINKING_LEVELS == ("low", "medium", "high")
    assert "minimal" not in VALID_THINKING_LEVELS
    assert background_thinking_config() == {"thinking_level": "medium"}
    assert "thinking_budget" not in background_thinking_config()


def test_unclear_speech_asks_to_repeat_instead_of_guessing():
    plan = plan_turn("Just")
    assert plan.canned_reply == ASK_TO_REPEAT
    assert plan.use_tools is False
    assert "catch" in ASK_TO_REPEAT.lower() or "again" in ASK_TO_REPEAT.lower()

    call = llm_call_for_plan(plan, tools=["fake-tool"])
    assert call.canned_reply == ASK_TO_REPEAT
    assert call.tools == []


def test_complete_questions_are_not_treated_as_cut_off():
    for text in (
        "What are you up to?",
        "What do you use to think of?",
        "What do you mean eating gadgets?",
        "What the hell?",
    ):
        plan = plan_turn(text)
        assert plan.canned_reply is None, text
        assert plan.depth == "simple", text
        assert plan.use_tools is False, text

    plan = plan_turn("What are you on?")
    assert plan.canned_reply is None
    assert plan.depth == "simple"

    plan = plan_turn("That's all.")
    assert plan.canned_reply is None
    assert plan.depth == "simple"


def test_classify_turn_depth_matches_the_stages():
    assert classify_turn_depth("thanks") == "simple"
    assert classify_turn_depth("who are you") == "simple"
    assert classify_turn_depth("what are you up to?") == "simple"
    assert classify_turn_depth("what do you mean eating gadgets?") == "simple"
    assert classify_turn_depth("play the song that's on") == "medium"
    assert classify_turn_depth("look this up online") == "deep"


def test_preemptive_llm_uses_the_latest_user_text_not_a_stale_repeat_plan():
    from src.agents.turn_policy import resolve_turn_plan
    from src.thinking import REPEAT_PLAN

    ctx = SimpleNamespace(
        items=[
            SimpleNamespace(
                role="user",
                type="message",
                text_content="What do you mean eating gadgets?",
            )
        ]
    )
    plan = resolve_turn_plan(ctx, REPEAT_PLAN)
    assert plan.canned_reply is None
    assert plan.depth == "simple"


def test_does_not_ask_to_repeat_twice_in_a_row():
    from src.agents.turn_policy import suppress_repeat_loop

    first = suppress_repeat_loop(plan_turn("Just"), already_asked=False)
    assert first.canned_reply
    second = suppress_repeat_loop(plan_turn("Just"), already_asked=True, text="Just")
    assert second.canned_reply is None
    assert second.use_tools is False


def test_try_again_is_a_retry_not_ask_to_repeat():
    assert not looks_like_unclear_speech("Try again.")
    plan = plan_turn("Try again.")
    assert plan.canned_reply is None
    assert plan.depth == "medium"
    assert plan.use_tools is True


def test_two_word_commands_are_not_treated_as_cut_off():
    for text in ("Play it", "Pause that", "Check now", "Skip this"):
        assert not looks_like_unclear_speech(text), text
        assert plan_turn(text).canned_reply is None, text


def test_companion_sets_an_ask_to_repeat_plan_on_unclear_speech():
    agent = CompanionAgent(greet_on_enter=False)
    message = SimpleNamespace(text_content="Just")

    import asyncio

    asyncio.run(agent.on_user_turn_completed(None, message))

    assert agent._pending_turn.canned_reply == ASK_TO_REPEAT


def test_companion_keeps_tools_for_a_real_app_request():
    agent = CompanionAgent(greet_on_enter=False)
    message = SimpleNamespace(text_content="Do you have access to my Gmail?")

    import asyncio

    asyncio.run(agent.on_user_turn_completed(None, message))

    assert agent._pending_turn.depth == "medium"
    assert agent._pending_turn.use_tools is True
    assert agent._pending_turn.canned_reply is None


def test_every_jinx_agent_uses_the_turn_policy():
    for cls in (CompanionAgent, ResearchAgent, AppsAgent):
        assert issubclass(cls, TurnPolicyMixin)


def _tool_call(name: str, call_id: str = "call-1"):
    return SimpleNamespace(
        type="function_call",
        name=name,
        call_id=call_id,
        arguments="{}",
    )


def _tool_output(
    name: str,
    output: str = "ok",
    *,
    is_error: bool = False,
    call_id: str = "call-1",
):
    return SimpleNamespace(
        type="function_call_output",
        name=name,
        output=output,
        is_error=is_error,
        call_id=call_id,
    )


def test_weather_and_time_results_are_spoken_by_the_llm():
    """Status-line canned weather made Jinx sound like a dashboard, not a companion."""

    from src.agents.turn_policy import canned_tool_followup

    weather = canned_tool_followup(
        SimpleNamespace(
            items=[
                _tool_output(
                    "jinx_get_weather",
                    "Live weather for Kumasi, Ghana:\n"
                    "Temperature: 25.2 °C\n"
                    "Feels like: 29.1 °C\n"
                    "Humidity: 80%\n"
                    "Precipitation: 0 mm\n"
                    "Wind speed: 8 km/h\n"
                    "Weather code: 3",
                )
            ]
        )
    )
    assert weather is None

    time_line = canned_tool_followup(
        SimpleNamespace(
            items=[
                _tool_output(
                    "jinx_get_current_time",
                    "Current time in Africa/Accra: Friday, August 21, 2026 at 08:56:00 AM.",
                )
            ]
        )
    )
    assert time_line is None


def test_handoff_tool_followup_does_not_speak_or_call_gemini():
    from src.agents.turn_policy import canned_tool_followup

    reply = canned_tool_followup(
        SimpleNamespace(
            items=[_tool_output("transfer_to_research", "Returning to research")]
        )
    )
    assert reply == ""


def test_successful_spotify_pause_skips_a_second_llm_round():
    from src.agents.turn_policy import canned_tool_followup, is_tool_followup

    ctx = SimpleNamespace(items=[_tool_output("SPOTIFY_PAUSE_PLAYBACK", "paused")])
    assert is_tool_followup(ctx) is True
    reply = canned_tool_followup(ctx)
    assert reply is not None
    assert "pause" in reply.lower()


def test_spotify_skip_and_play_also_get_a_short_canned_line():
    from src.agents.turn_policy import canned_tool_followup

    skip = canned_tool_followup(
        SimpleNamespace(items=[_tool_output("SPOTIFY_SKIP_TO_NEXT", "ok")])
    )
    play = canned_tool_followup(
        SimpleNamespace(items=[_tool_output("SPOTIFY_START_PLAYBACK", "ok")])
    )
    assert skip is not None and "skip" in skip.lower()
    assert play is not None and "play" in play.lower()


def test_failed_or_unknown_tools_are_not_canned():
    from src.agents.turn_policy import canned_tool_followup, is_tool_followup

    failed = SimpleNamespace(
        items=[_tool_output("SPOTIFY_PAUSE_PLAYBACK", "TOOL_FAILED", is_error=True)]
    )
    playing = SimpleNamespace(
        items=[_tool_output("SPOTIFY_GET_CURRENTLY_PLAYING", "Blinding Lights")]
    )
    assert canned_tool_followup(failed) is None
    assert canned_tool_followup(playing) is None
    assert is_tool_followup(SimpleNamespace(items=[])) is False


def test_gmail_fetch_followup_is_spoken_without_a_second_llm():
    from src.agents.turn_policy import canned_tool_followup, is_tool_followup

    ctx = SimpleNamespace(
        items=[
            _tool_output(
                "GMAIL_FETCH_EMAILS",
                "From: Deepgram <hello@deepgram.com>\n"
                "Subject: From STT to a full Voice Agent.\n"
                "Date: 2026-08-21\n"
                "Preview: pipeline pipeline",
            )
        ]
    )
    assert is_tool_followup(ctx) is True
    reply = canned_tool_followup(ctx)
    assert reply is not None
    assert "Deepgram" in reply
    assert "Voice Agent" in reply


def test_gmail_fetch_with_blank_output_name_still_skips_gemini():
    """MCP FunctionCallOutput often leaves name empty; Gemini then hung on the dump."""

    from src.agents.turn_policy import canned_tool_followup

    inbox = (
        "From: Deepgram <hello@deepgram.com>\n"
        "Subject: From STT to a full Voice Agent.\n"
        "Date: 2026-08-21"
    )
    ctx = SimpleNamespace(
        items=[
            _tool_call("GMAIL_FETCH_EMAILS", call_id="gmail-1"),
            _tool_output("", inbox, call_id="gmail-1"),
        ]
    )
    reply = canned_tool_followup(ctx)
    assert reply is not None
    assert "Deepgram" in reply
    assert "Voice Agent" in reply


def test_gmail_fetch_after_apps_handoff_speaks_the_inbox_line():
    from src.agents.turn_policy import canned_tool_followup

    inbox = (
        "From: Deepgram <hello@deepgram.com>\n"
        "Subject: From STT to a full Voice Agent.\n"
        "Date: 2026-08-21"
    )
    ctx = SimpleNamespace(
        items=[
            _tool_output("transfer_to_apps", "Handing off to apps", call_id="xfer-1"),
            _tool_call("GMAIL_FETCH_EMAILS", call_id="gmail-1"),
            _tool_output("GMAIL_FETCH_EMAILS", inbox, call_id="gmail-1"),
        ]
    )
    reply = canned_tool_followup(ctx)
    assert reply is not None
    assert reply != ""
    assert "Deepgram" in reply


_ACCSHOP_FLAT_PAYLOAD = (
    'From: "ACC.SHOP" Subject: Your Discount Code is Here 🔥 Date: '
    "2026-08-21T15:07:22Z Preview: ( https://acc.shop ) Dashboard ( "
    "https://acc.shop ) ******************** 20% Discount For You "
    "******************** ( https://acc.shop ) Hi, Derrick We've just added "
    "a 20% discount code to your ACC.SHOP account! Reveal Your Code Before "
    "It Expires! This is a limited time offer - act fast! Coupon Code: "
    "OFFER20 Start Shopping Now ( https://acc.shop ) Terms of Service ( "
    "https://acc.shop/legal/terms-of-service ) Privacy Policy ( "
    "https://acc.shop/legal/privacy-policy ) Unsubscribe From This List "
    "***REDACTED*** | Manage Email Preferences"
)


def test_flat_accshop_gmail_payload_is_summarized_not_read_verbatim():
    """Live Gmail output was one line; sender ate Subject/Date/Preview and TTS read it."""

    from src.agents.turn_policy import _spoken_gmail_line, canned_tool_followup

    spoken = _spoken_gmail_line(_ACCSHOP_FLAT_PAYLOAD)
    lowered = spoken.lower()
    assert "acc.shop" in lowered
    assert "discount code is here" in lowered
    assert "promotional" in lowered
    assert "read more" in lowered
    assert "https://" not in lowered
    assert "unsubscribe" not in lowered
    assert "privacy" not in lowered
    assert "offer20" not in lowered
    assert "terms of service" not in lowered
    assert "subject:" not in lowered
    assert "preview:" not in lowered
    assert "date:" not in lowered
    assert len(spoken) < 280

    reply = canned_tool_followup(
        SimpleNamespace(
            items=[_tool_output("GMAIL_FETCH_EMAILS", _ACCSHOP_FLAT_PAYLOAD)]
        )
    )
    assert reply == spoken


def test_newline_gmail_payload_still_speaks_sender_and_subject():
    from src.agents.turn_policy import _spoken_gmail_line

    spoken = _spoken_gmail_line(
        "From: Deepgram <hello@deepgram.com>\n"
        "Subject: From STT to a full Voice Agent.\n"
        "Date: 2026-08-21\n"
        "Preview: pipeline pipeline https://example.com unsubscribe"
    )
    assert "Deepgram" in spoken
    assert "Voice Agent" in spoken
    assert "https://" not in spoken.lower()
    assert "unsubscribe" not in spoken.lower()
    assert "pipeline" not in spoken.lower()


def test_unparseable_gmail_payload_does_not_dump_raw_text():
    from src.agents.turn_policy import _spoken_gmail_line

    spoken = _spoken_gmail_line(
        "https://acc.shop/legal/privacy-policy Unsubscribe From This List"
    )
    assert spoken == "I checked your inbox."
    assert "https://" not in spoken


def test_canned_weather_does_not_replay_after_the_next_user_turn():
    from src.agents.turn_policy import canned_tool_followup, is_tool_followup

    weather = _tool_output(
        "jinx_get_weather",
        "Live weather for Kumasi, Ghana:\nTemperature: 26.0\nFeels like: 30.0",
    )
    spoken = SimpleNamespace(
        type="message",
        role="assistant",
        text_content="It's about 26 degrees in Kumasi, feels like 30.",
    )
    nxt = SimpleNamespace(
        type="message",
        role="user",
        text_content="Do you have access to Spotify?",
    )
    ctx = SimpleNamespace(items=[weather, spoken, nxt])
    assert canned_tool_followup(ctx) is None
    assert is_tool_followup(ctx) is False


def test_apply_thinking_config_can_clear_thinking_for_tool_followups():
    from livekit.agents.types import NOT_GIVEN

    google_llm = SimpleNamespace(
        _opts=SimpleNamespace(thinking_config={"thinking_level": "low"})
    )
    apply_thinking_config(google_llm, None)
    assert google_llm._opts.thinking_config is NOT_GIVEN


def test_apply_thinking_config_skips_groq_so_backup_stays_cheap():
    google_llm = SimpleNamespace(
        model="gemini-3.5-flash",
        _opts=SimpleNamespace(thinking_config={"thinking_level": "low"}, model="gemini-3.5-flash"),
    )

    class _Groq:
        _opts = SimpleNamespace(extra_kwargs={})

    groq_llm = _Groq()
    groq_llm.__class__.__module__ = "livekit.plugins.groq.services"
    adapter = SimpleNamespace(_llm_instances=[google_llm, groq_llm])
    apply_thinking_config(adapter, "high")
    assert google_llm._opts.thinking_config["thinking_level"] == "high"
    assert groq_llm._opts.extra_kwargs == {}
    google_llm = SimpleNamespace(
        model="gemini-3.5-flash",
        _opts=SimpleNamespace(thinking_config={"thinking_level": "low"}, model="gemini-3.5-flash"),
    )
    inference_llm = SimpleNamespace(_opts=SimpleNamespace(extra_kwargs={}))
    adapter = SimpleNamespace(_llm_instances=[google_llm, inference_llm])

    apply_thinking_config(adapter, "high")

    assert google_llm._opts.thinking_config["thinking_level"] == "high"
    assert inference_llm._opts.extra_kwargs["reasoning_effort"] == "high"
    assert not hasattr(google_llm._opts, "max_output_tokens")
    assert "max_tokens" not in inference_llm._opts.extra_kwargs


def test_gemini_37_never_requests_unsupported_minimal_thinking():
    """gemini-3.7-flash 400s on thinking_level MINIMAL and falls back every turn."""

    from src.thinking import thinking_level_for

    assert thinking_level_for("simple") == "low"
    assert thinking_level_for("simple") != "minimal"
    assert "minimal" not in {
        thinking_level_for(depth) for depth in ("simple", "medium", "deep")
    }


def test_companion_instructions_spell_out_speed_stages():
    lowered = COMPANION_ROLE.lower()
    assert "simple" in lowered
    assert "medium" in lowered
    assert "deep" in lowered
    assert "ask" in lowered and "repeat" in lowered
    assert "acknowledgement" in lowered or "original request" in lowered


def test_research_instructions_use_deep_thinking_for_real_investigation():
    lowered = RESEARCH_ROLE.lower()
    assert "deep" in lowered or "background" in lowered


@pytest.mark.asyncio
async def test_canned_repeat_skips_the_llm(monkeypatch):
    agent = CompanionAgent(greet_on_enter=False)
    agent._pending_turn = plan_turn("Just")
    monkeypatch.setattr(
        agent,
        "_get_activity_or_raise",
        lambda: (_ for _ in ()).throw(AssertionError("LLM should not run")),
    )

    chunks = []
    result = agent.llm_node(None, [], None)
    async for chunk in result:
        chunks.append(chunk)

    assert chunks == [ASK_TO_REPEAT]
