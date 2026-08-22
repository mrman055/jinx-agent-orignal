"""Jinx spoken-voice pipeline: TTS model, expressive options, and spoken text.

Deepgram Aura-1 (asteria) is retired and reads flat. Default speech goes through
LiveKit Inference Cartesia Sonic-3 with expressive markup, so the LLM can steer
emotion and pacing per turn. No extra Cartesia API key is required.

Swap the voice without code changes:

    JINX_TTS_MODEL=cartesia/sonic-3
    JINX_TTS_VOICE=9626c31c-bec5-4cca-baa8-f8ba9e84c8bc

Other LiveKit Inference examples:

    JINX_TTS_MODEL=elevenlabs/eleven_multilingual_v2
    JINX_TTS_VOICE=cgSgspJ2msm6clMCkdW9

    JINX_TTS_MODEL=deepgram/aura-2
    JINX_TTS_VOICE=athena
"""

from __future__ import annotations

import os
import re
from typing import Any

from livekit.agents import inference
from livekit.agents import tts as lk_tts
from livekit.plugins import deepgram

# LiveKit suggested Cartesia voice: Jacqueline, confident young American female.
# https://docs.livekit.io/agents/models/tts/
DEFAULT_TTS_MODEL = "cartesia/sonic-3"
DEFAULT_TTS_VOICE = "9626c31c-bec5-4cca-baa8-f8ba9e84c8bc"
DEFAULT_TTS_LANGUAGE = "en"
DEFAULT_TTS_FALLBACK = "aura-2-andromeda-en"

# ElevenLabs voice-settings when that provider is selected.
# Lower stability + some style exaggeration = more emotional variance.
ELEVENLABS_STABILITY = 0.40
ELEVENLABS_STYLE = 0.50
ELEVENLABS_SIMILARITY = 0.75

_EXPRESSIVE_PROVIDERS = frozenset({"cartesia", "fishaudio", "inworld", "xai"})

_DEFAULT_VOICES = {
    "cartesia": DEFAULT_TTS_VOICE,
    "elevenlabs": "cgSgspJ2msm6clMCkdW9",  # Jessica — playful American female
    "deepgram": "athena",
    "fishaudio": "9a9cf47702da476aa4629e2506d4a857",  # Hannah — conversational
    "inworld": "Ashley",
}

_CODE_FENCE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
_HEADER = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_BULLET = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_NUMBERED = re.compile(r"^\s*\d+\.\s+", re.MULTILINE)
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_URL = re.compile(r"https?://\S+", re.IGNORECASE)

JINX_TTS_APPEND = (
    "You are Jinx, a warm personal companion talking to Vander. "
    "Match his energy. Stay calm and confident — never sarcastic, "
    "never customer-support bright. Keep laughs and sighs rare. "
    "Emotion should fit the moment, not every sentence."
)


def tts_provider(model: str) -> str:
    """Return the LiveKit Inference provider prefix (cartesia, elevenlabs, …)."""

    return (model or "").split("/", 1)[0].strip().lower()


def tts_supports_expressive(model: str) -> bool:
    """True when LiveKit can inject delivery markup for this TTS model."""

    return tts_provider(model) in _EXPRESSIVE_PROVIDERS


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _truthy(value: str, default: bool = True) -> bool:
    if not value:
        return default
    return value.lower() not in {"0", "false", "no", "off"}


def _float_env(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def configured_tts_model() -> str:
    return _env("JINX_TTS_MODEL", DEFAULT_TTS_MODEL) or DEFAULT_TTS_MODEL


def configured_tts_voice(model: str | None = None) -> str:
    model = model or configured_tts_model()
    explicit = _env("JINX_TTS_VOICE")
    if explicit:
        return explicit
    if ":" in model:
        _, voice = model.rsplit(":", 1)
        if voice:
            return voice
    return _DEFAULT_VOICES.get(tts_provider(model), DEFAULT_TTS_VOICE)


def spoken_for_tts(text: str) -> str:
    """Strip markdown and URLs from canned lines so TTS does not read them.

    Expressive ``<expr …>`` tags are kept — LiveKit converts those for the
    engine and strips them from the transcript.
    """

    value = str(text or "")
    if not value.strip():
        return ""

    value = _CODE_FENCE.sub(" ", value)
    value = _LINK.sub(r"\1", value)
    value = _URL.sub("", value)
    value = _INLINE_CODE.sub(r"\1", value)
    value = _BOLD.sub(r"\1", value)
    value = _ITALIC.sub(r"\1", value)
    value = _HEADER.sub("", value)
    value = _BULLET.sub("", value)
    value = _NUMBERED.sub("", value)
    value = value.replace("**", "").replace("__", "")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def build_tts_extra_kwargs(model: str | None = None) -> dict[str, Any]:
    """Provider-specific synthesis knobs. Emotion is left to expressive mode."""

    model = model or configured_tts_model()
    provider = tts_provider(model)

    if provider == "cartesia":
        speed = _float_env("JINX_TTS_SPEED", 1.0)
        kwargs: dict[str, Any] = {"speed": speed}
        return kwargs

    if provider == "elevenlabs":
        return {
            "stability": _float_env("JINX_TTS_STABILITY", ELEVENLABS_STABILITY),
            "style": _float_env("JINX_TTS_STYLE", ELEVENLABS_STYLE),
            "similarity_boost": _float_env(
                "JINX_TTS_SIMILARITY", ELEVENLABS_SIMILARITY
            ),
            "enable_ssml_parsing": True,
            "apply_text_normalization": "on",
        }

    return {}


def build_inference_tts(model: str | None = None) -> inference.TTS:
    """LiveKit Inference TTS (Cartesia / ElevenLabs / Aura-2, same Cloud quota)."""

    model = model or configured_tts_model()
    voice = configured_tts_voice(model)
    language = _env("JINX_TTS_LANGUAGE", DEFAULT_TTS_LANGUAGE) or DEFAULT_TTS_LANGUAGE
    extra = build_tts_extra_kwargs(model)

    kwargs: dict[str, Any] = {
        "model": model.split(":", 1)[0],
        "voice": voice,
        "language": language,
    }
    if extra:
        kwargs["extra_kwargs"] = extra

    return inference.TTS(**kwargs)


def build_deepgram_plugin_tts(model: str | None = None) -> deepgram.TTS | None:
    """Deepgram plugin TTS billed on DEEPGRAM_API_KEY, not LiveKit Inference."""

    if not _env("DEEPGRAM_API_KEY"):
        return None

    plugin_model = model or _env("JINX_TTS_FALLBACK", DEFAULT_TTS_FALLBACK)
    if "/" in plugin_model or ":" in plugin_model:
        # Old inference-style fallback (deepgram/aura-2:athena) is the same
        # 429 bucket as Cartesia. Map it to the plugin Aura-2 female default.
        plugin_model = DEFAULT_TTS_FALLBACK

    return deepgram.TTS(model=plugin_model)


def _use_inference_tts_primary() -> bool:
    """Cartesia/ElevenLabs first only when asked, or when Deepgram is unavailable."""

    if not _env("DEEPGRAM_API_KEY"):
        return True
    if _truthy(_env("JINX_TTS_PREFER_INFERENCE"), default=False):
        return True
    configured = _env("JINX_TTS_MODEL")
    return bool(configured) and configured != DEFAULT_TTS_MODEL


def build_tts() -> lk_tts.TTS:
    """Build the spoken-voice engine used by AgentSession.

    Deepgram Aura-2 Andromeda is primary so a LiveKit Inference TTS 429
    cannot mute the session. Set JINX_TTS_PREFER_INFERENCE=true to put
    Cartesia (or JINX_TTS_MODEL) first with Andromeda as backup.
    """

    plugin = build_deepgram_plugin_tts()
    if not _use_inference_tts_primary():
        return plugin  # type: ignore[return-value]

    primary = build_inference_tts()
    if plugin is None:
        return primary
    return lk_tts.FallbackAdapter([primary, plugin], max_retry_per_tts=1)


def expressive_enabled(model: str | None = None) -> bool:
    if not _use_inference_tts_primary():
        return False
    model = model or configured_tts_model()
    if not tts_supports_expressive(model):
        return False
    return _truthy(_env("JINX_TTS_EXPRESSIVE"), default=True)


def build_expressive_options() -> dict[str, Any] | bool:
    """AgentSession ``expressive=`` value. False when the TTS cannot render it."""

    if not expressive_enabled():
        return False

    return {
        "speech_steering": {
            "pace": "normal",
            "disfluencies": True,
        },
        "tts_instructions_append": JINX_TTS_APPEND,
    }
