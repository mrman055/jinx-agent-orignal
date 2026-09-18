"""Per-turn reply depth: simple (fast), medium (one tool), deep (think).

Gemini 3.7 Flash uses ``thinking_level`` (low/medium/high), not the older
``thinking_budget`` integer. Live voice always stays on ``low``.
Docs: https://ai.google.dev/gemini-api/docs/thinking
https://docs.livekit.io/agents/models/llm/gemini/
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from src.clarity import looks_like_unclear_speech, rewrite_likely_stt

TurnDepth = Literal["simple", "medium", "deep"]

ASK_TO_REPEAT = "I didn't catch that clearly. Could you say it again?"

# 3.7 Flash rejects "minimal" (HTTP 400). Valid values are only these three.
VALID_THINKING_LEVELS = ("low", "medium", "high")
# ~0.74s TTFT vs ~9.8s median at high — high is not viable for live voice.
LIVE_VOICE_THINKING_LEVEL = "low"
# Reserved for async work that does not block TTS (not used by llm_node).
BACKGROUND_THINKING_LEVEL = "medium"

_THINKING_LEVEL: dict[TurnDepth, str] = {
    "simple": LIVE_VOICE_THINKING_LEVEL,
    "medium": LIVE_VOICE_THINKING_LEVEL,
    "deep": LIVE_VOICE_THINKING_LEVEL,
}

_REASONING_EFFORT: dict[str, str] = {
    "low": "low",
    "medium": "medium",
    "high": "high",
}

_SIMPLE_MARKERS = (
    "how are you",
    "how's it going",
    "hows it going",
    "what's up",
    "whats up",
    "who are you",
    "what's your name",
    "thanks",
    "thank you",
    "i'm good",
    "i'm great",
    "i'm fine",
    "i'm doing",
    "im doing",
    "good to hear",
    "hey jinx",
    "hi jinx",
    "hello",
    "good morning",
    "good night",
    "i missed you",
    "what are you up",
    "what are you doing",
    "what's going on",
    "whats going on",
    "what do you mean",
    "what do you do",
    "what can you do",
    "what the hell",
    "what's that",
    "whats that",
)

_DEEP_MARKERS = (
    "summarize",
    "summarise",
    "in detail",
    "explain",
    "research",
    "look this up",
    "look it up",
    "look up",
    "compare",
    "tradeoff",
    "trade-off",
    "recommend",
    "analyze",
    "analyse",
    "investigate",
    "break down",
    "write a",
    "draft a",
    "plan out",
    "why does",
    "how does",
    "walk me through",
)

_MEDIUM_MARKERS = (
    "spotify",
    "gmail",
    "email",
    "weather",
    "play ",
    "pause",
    "playlist",
    "remember",
    "recall",
    "reminder",
    "whatsapp",
    "home assistant",
    "open ",
    "send ",
    "search",
    "look that up",
    "access to",
    "connected",
    "last gmail",
    "last email",
    "who sent",
    "what time",
    "what is my",
    "playing",
    "try again",
    "do it again",
    "once more",
    "retry",
)


@dataclass(frozen=True)
class TurnPlan:
    depth: TurnDepth
    thinking_level: str
    use_tools: bool
    canned_reply: str | None = None


SIMPLE_PLAN = TurnPlan(
    depth="simple",
    thinking_level=_THINKING_LEVEL["simple"],
    use_tools=False,
)
MEDIUM_PLAN = TurnPlan(
    depth="medium",
    thinking_level=_THINKING_LEVEL["medium"],
    use_tools=True,
)
DEEP_PLAN = TurnPlan(
    depth="deep",
    thinking_level=_THINKING_LEVEL["deep"],
    use_tools=True,
)
REPEAT_PLAN = TurnPlan(
    depth="simple",
    thinking_level=_THINKING_LEVEL["simple"],
    use_tools=False,
    canned_reply=ASK_TO_REPEAT,
)


def thinking_level_for(depth: TurnDepth) -> str:
    """Live conversation always uses low thinking, including deep/tool turns."""

    return _THINKING_LEVEL[depth]


def model_supports_thinking_level(model: str) -> bool:
    """Gemini 3.x uses thinking_level; 2.x and earlier reject it at chat time."""

    name = str(model or "").lower().strip()
    return "gemini-3" in name


def thinking_config_for(level: str, *, model: str | None = None) -> dict[str, str] | None:
    """Gemini 3.7 Flash config. Returns None when the model has no thinking_level."""

    if model is not None and not model_supports_thinking_level(model):
        return None
    safe = level if level in VALID_THINKING_LEVELS else LIVE_VOICE_THINKING_LEVEL
    return {"thinking_level": safe}


def live_voice_thinking_config(model: str | None = None) -> dict[str, str] | None:
    return thinking_config_for(LIVE_VOICE_THINKING_LEVEL, model=model)


def background_thinking_config(model: str | None = None) -> dict[str, str] | None:
    """For non-realtime jobs only. Background research today uses search_web."""

    return thinking_config_for(BACKGROUND_THINKING_LEVEL, model=model)


def classify_turn_depth(text: str) -> TurnDepth:
    """Pick a thinking stage from the latest user utterance."""

    lowered = " ".join(str(text or "").lower().split())
    if not lowered:
        return "simple"

    if any(marker in lowered for marker in _DEEP_MARKERS):
        return "deep"
    if any(marker in lowered for marker in _MEDIUM_MARKERS):
        return "medium"
    if any(marker in lowered for marker in _SIMPLE_MARKERS):
        return "simple"
    short_chat = len(lowered.split()) <= 8
    no_action_verb = not any(
        verb in lowered
        for verb in (
            "play",
            "send",
            "open",
            "search",
            "remind",
            "remember",
            "check",
            "try",
            "pause",
            "skip",
        )
    )
    if short_chat and no_action_verb:
        return "simple"
    return "medium"


def plan_as_speech(text: str) -> TurnPlan:
    """Classify a turn that should be answered, never canned as ask-to-repeat."""

    depth = classify_turn_depth(rewrite_likely_stt(text))
    if depth == "simple":
        return SIMPLE_PLAN
    if depth == "deep":
        return DEEP_PLAN
    return MEDIUM_PLAN


def plan_turn(text: str) -> TurnPlan:
    """Decide whether to ask for a repeat, skip tools, or think longer."""

    cleaned = rewrite_likely_stt(text)
    if looks_like_unclear_speech(cleaned):
        return REPEAT_PLAN
    return plan_as_speech(cleaned)


def extra_kwargs_for(level: str, *, model: str | None = None) -> dict[str, Any]:
    """Google plugin uses thinking_level; LiveKit Inference uses reasoning_effort."""

    config = thinking_config_for(level, model=model)
    kwargs: dict[str, Any] = {
        "reasoning_effort": _REASONING_EFFORT.get(level, "low"),
    }
    if config is not None:
        kwargs["thinking_config"] = config
    return kwargs


def apply_thinking_config(llm_obj: object, level: str | None) -> None:
    """Mutate Google / Inference LLM options for this turn's thinking stage.

    Pass ``None`` to drop thinking for a tool follow-up. Gemini 3.x 400s when
    a function-call turn is missing a thought_signature; skipping thinking on
    the follow-up avoids that stall. Uses thinking_level, never thinking_budget.
    """

    from livekit.agents.types import NOT_GIVEN

    instances = getattr(llm_obj, "_llm_instances", None)
    targets = list(instances) if instances else [llm_obj]
    effort = _REASONING_EFFORT.get(level or "", "low")

    for instance in targets:
        if "groq" in type(instance).__module__:
            continue
        opts = getattr(instance, "_opts", None)
        if opts is None:
            continue
        model_name = str(
            getattr(instance, "model", "") or getattr(opts, "model", "")
        ).lower()
        if level:
            thinking_cfg = thinking_config_for(level, model=model_name)
            thinking: Any = thinking_cfg if thinking_cfg is not None else NOT_GIVEN
        else:
            thinking = NOT_GIVEN
        if hasattr(opts, "thinking_config"):
            opts.thinking_config = thinking
        extra = getattr(opts, "extra_kwargs", None)
        if isinstance(extra, dict):
            model_name = str(
                getattr(instance, "model", "") or getattr(opts, "model", "")
            ).lower()
            # gpt-4o-mini rejects reasoning_effort. Only attach it on models
            # that actually use it (Gemini thinking is set on thinking_config).
            if "gpt-4o" in model_name:
                extra.pop("reasoning_effort", None)
            elif level:
                extra["reasoning_effort"] = effort
            else:
                extra.pop("reasoning_effort", None)
            extra.pop("max_tokens", None)
