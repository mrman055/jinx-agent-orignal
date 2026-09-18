"""
Jinx LiveKit voice agent entrypoint.

Architecture (Phase 3):

  LiveKit room
      → AgentSession (Deepgram STT/TTS + Gemini LLM)
      → CompanionAgent (default)
          ├── transfer_to_research → ResearchAgent
          └── transfer_to_apps → AppsAgent

  Shared: persona, memory, safety gate, task manager across handoffs.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Running this file directly (python src/agent.py, as the Dockerfile does) puts
# src/ on sys.path instead of the repo root, so the src.* package imports below
# need the project root added explicitly.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# Load env before modules that read COMPOSIO_* / provider keys at import time.
# override=True so an empty shell GROQ_API_KEY cannot block .env.local.
load_dotenv(_PROJECT_ROOT / ".env.local", override=True)


def _configure_local_runtime() -> None:
    """Keep OTLP export from blocking TTS when Cloud telemetry is slow."""

    if os.getenv("JINX_DISABLE_OTEL", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }:
        os.environ.setdefault("OTEL_SDK_DISABLED", "true")


_configure_local_runtime()

from livekit.agents import (  # noqa: E402
    AgentServer,
    AgentSession,
    JobContext,
    TurnHandlingOptions,
    cli,
    inference,
    llm,
    room_io,
)
from livekit.agents.tokenize.basic import split_words  # noqa: E402
from livekit.plugins import ai_coustics, deepgram, google  # noqa: E402

# Groq's plugin registers OpenAI on import. That must happen on the main
# thread; lazy imports inside a job runner raise and mute Gemini failover.
try:
    from livekit.plugins import groq as _groq_plugin  # noqa: E402, F401
except Exception:
    _groq_plugin = None  # noqa: N816 — optional plugin probe only

from src.agents import CompanionAgent  # noqa: E402
from src.agents.context import build_memory_context  # noqa: E402
from src.activity_feed import (  # noqa: E402
    bind_room,
    clear_room,
    publish_chat,
    publish_tools_finished,
    publish_tools_started,
)
from src.apps_status import connected_apps_context_live  # noqa: E402
from src.capabilities.apply import bootstrap_capabilities  # noqa: E402
from src.capabilities.bridge import attach_capability_bridge  # noqa: E402
from src.capabilities.catalog import capabilities_session_note  # noqa: E402
from src.capabilities.dashboard import (  # noqa: E402
    bind_session_refresh,
    start_local_dashboard,
)
from src.capture import MemoryCapture, turn_from_conversation_item  # noqa: E402
from src.embedding_worker import wait_for_pending  # noqa: E402
from src.evals import evaluate_transcript, turns_from_session  # noqa: E402
from src.memory import (  # noqa: E402
    backfill_embeddings,
    count_inferred_memories,
    get_important_memories,
)
from src.observability import SessionObserver  # noqa: E402
from src.persona import JINX_INSTRUCTIONS  # noqa: E402
from src.proactive import ReminderManager  # noqa: E402
from src.safety import ActionGate  # noqa: E402
from src.session.registry import bind_live_session, clear_live_session  # noqa: E402
from src.standing import ensure_standing_memories  # noqa: E402
from src.storage import current_user_id, run_db, set_current_user  # noqa: E402
from src.storage.db import ephemeral_storage_warning  # noqa: E402
from src.tasks import TaskManager  # noqa: E402
from src.tasks.resume import resume_background_work  # noqa: E402
from src.thinking import live_voice_thinking_config  # noqa: E402
from src.voice import build_expressive_options, build_tts  # noqa: E402
from src.groq_fallback import build_groq_llm  # noqa: E402

# Backward-compatible alias used by existing tests and imports.
DefaultAgent = CompanionAgent

logger = logging.getLogger("agent-Jinx_3932")

# Short enough that a console run or an odd join order still greets promptly.
PARTICIPANT_WAIT_SECONDS = 5.0

# Text/reasoning/Composio tool-calling only. Gemini Flash does not support
# Gemini Live or native audio — STT/TTS stay on Deepgram (see src/voice.py).
# https://docs.livekit.io/agents/models/llm/gemini/
# 3.7 504s in live voice and starves TTS. 3.5 is the speaking model;
# 3.7 is backup if 3.5 fails. Groq is a last-resort tertiary when
# GROQ_API_KEY is set (Gemini free-tier 429 must not mute the session).
# Do not default to LiveKit Inference openai/gpt-4o-mini — that quota is
# empty (inference_quota_exceeded) and mutes the session.
PRIMARY_LLM_MODEL = "gemini-3.5-flash"
DEFAULT_FALLBACK_LLM_MODEL = "gemini-3.7-flash"
# Free-tier / local testing: set JINX_LLM_PRIMARY_MODEL=gemini-2.0-flash and
# JINX_LLM_FALLBACK_MODEL= (empty) in .env.local to conserve quota.
# Google rejects deadlines under 10s. Stay at that floor so a stuck 3.7
# flash request fails over instead of sitting silent for 15s.
LLM_ATTEMPT_TIMEOUT_SECONDS = 10.0

server = AgentServer()


@server.once("worker_started")
def _start_local_api() -> None:
    """Expose settings/tasks APIs before the first voice room connects."""

    loop = asyncio.get_event_loop()
    asyncio.run_coroutine_threadsafe(start_local_dashboard(), loop)


def _google_model_name(raw: str) -> str:
    """Accept ``gemini-3.5-flash`` or the older ``google/gemini-3.5-flash`` form."""

    name = raw.strip()
    if name.startswith("google/"):
        return name.split("/", 1)[1]
    return name


def _is_google_model(raw: str) -> bool:
    name = raw.strip().lower()
    return name.startswith("gemini") or name.startswith("google/")


def _resolve_primary_model() -> str:
    """Explicit env wins; default stays gemini-3.5-flash for production voice."""

    explicit = os.getenv("JINX_LLM_PRIMARY_MODEL", "").strip()
    if explicit:
        return _google_model_name(explicit)
    return PRIMARY_LLM_MODEL


def _resolve_fallback_model() -> str:
    """Gemini 3.7 by default. Explicit env wins (including empty to disable)."""

    explicit = os.getenv("JINX_LLM_FALLBACK_MODEL")
    if explicit is not None:
        return explicit
    return DEFAULT_FALLBACK_LLM_MODEL


def _build_google_llm(model: str) -> llm.LLM:
    thinking = live_voice_thinking_config(model)
    kwargs: dict[str, Any] = {"model": _google_model_name(model)}
    if thinking is not None:
        kwargs["thinking_config"] = thinking
    return google.LLM(**kwargs)


def _build_fallback_llm(model: str) -> llm.LLM | None:
    """Gemini / Inference backup if primary fails."""

    name = model.strip()
    if not name:
        return None
    if _is_google_model(name):
        return _build_google_llm(name)
    try:
        # Agent Fallback Adapter + LiveKit Inference LLM
        # https://docs.livekit.io/agents/logic/fallback-strategies/
        return inference.LLM(model=name)
    except Exception:
        logger.warning(
            "Fallback model '%s' could not be created; continuing without one",
            name,
        )
        return None


def _build_groq_llm() -> llm.LLM | None:
    """Last-resort voice LLM when Gemini is quota-exhausted."""

    return build_groq_llm()


def build_llm() -> llm.LLM:
    """
    Gemini primary, optional Gemini/Inference secondary, optional Groq tertiary.

    Set JINX_LLM_PREFER_GROQ=true to put Groq first (use when Gemini free-tier
    quota is exhausted so the session still speaks).
    https://docs.livekit.io/agents/models/llm/gemini/
    https://docs.livekit.io/agents/models/llm/groq/
    """

    prefer_groq = os.getenv("JINX_LLM_PREFER_GROQ", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    groq_llm = _build_groq_llm()
    if prefer_groq and groq_llm is None:
        logger.error(
            "[Jinx LLM] JINX_LLM_PREFER_GROQ=true but Groq LLM could not be built "
            "(need JINX_USE_GROQ=true and a working GROQ_API_KEY / groq plugin)"
        )

    models: list[llm.LLM] = []
    if prefer_groq and groq_llm is not None:
        models.append(groq_llm)

    primary_model = _resolve_primary_model()
    models.append(_build_google_llm(primary_model))

    fallback_model = _resolve_fallback_model()
    fallback = _build_fallback_llm(fallback_model)
    if fallback is not None:
        models.append(fallback)

    if groq_llm is not None and groq_llm not in models:
        models.append(groq_llm)

    if len(models) == 1:
        return models[0]

    logger.info(
        "LLM chain=%s prefer_groq=%s",
        [
            f"{getattr(m, 'model', type(m).__name__)}@{type(m).__module__}"
            for m in models
        ],
        prefer_groq,
    )
    return llm.FallbackAdapter(
        models,
        attempt_timeout=LLM_ATTEMPT_TIMEOUT_SECONDS,
        retry_on_chunk_sent=False,
    )


async def _resolve_user_id(ctx: JobContext) -> str:
    """
    Identify who this session belongs to so memory stays scoped to them.

    Jinx is a personal companion, so single-user is the default: everything
    stays under one shared profile and existing memories keep working. Set
    JINX_MULTI_USER=true to scope memory per LiveKit participant instead, or
    JINX_USER_ID to pin every session to one profile.
    """

    pinned = os.getenv("JINX_USER_ID", "").strip()
    if pinned:
        return pinned

    if os.getenv("JINX_MULTI_USER", "false").strip().lower() not in {
        "1",
        "true",
        "yes",
    }:
        return ""

    try:
        participant = await asyncio.wait_for(
            ctx.wait_for_participant(),
            timeout=PARTICIPANT_WAIT_SECONDS,
        )
    except Exception:
        # Never let identity resolution delay the greeting.
        logger.warning("No participant identity available; using the default user")
        return ""

    return participant.identity or ""


async def on_session_end(ctx: JobContext) -> None:
    """Log a compact session identifier payload. The full transcript stays in Cloud insights."""

    try:
        report = ctx.make_session_report()
        payload = {
            "event": "session_report",
            "job_id": getattr(report, "job_id", None),
            "room": getattr(getattr(ctx, "room", None), "name", None),
            "user_id": current_user_id(),
        }
        logging.getLogger("jinx.metrics").info(json.dumps(payload, default=str))
    except Exception:
        logger.warning("Session report could not be built", exc_info=True)


# Console speakers leaking into the mic were treated as barge-in: VAD fired
# with an empty STT buffer, LiveKit paused TTS for false_interruption_timeout
# (2s), then resumed. Keep interruptions on. Require one STT word so "Stop."
# still cuts in, while empty echo does not. Do not require two words.
# https://docs.livekit.io/agents/logic/turns/tuning/
def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _truthy_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return raw.lower() not in {"0", "false", "no", "off"}


INTERRUPTION_MIN_DURATION_S = _float_env("JINX_INTERRUPTION_MIN_DURATION", 0.85)
INTERRUPTION_MIN_WORDS = 1


def transcript_meets_interruption_gate(text: str) -> bool:
    """Same word-count gate LiveKit uses before pausing agent speech."""

    return len(split_words(text, split_character=True)) >= INTERRUPTION_MIN_WORDS


def build_turn_handling() -> TurnHandlingOptions:
    """
    Fast replies without cutting Vander off.

    Dynamic endpointing learns his pause length so a mid-sentence breath is
    not a new turn, and max_delay caps how long noise can stall. The LLM
    still starts during that wait; TTS waits until the turn is confirmed
    so a discarded draft is not spoken as a stutter.
    https://docs.livekit.io/agents/multimodality/audio/#preemptive-generation

    Interruptions stay enabled. Speaker echo on console was pausing playback
    for 2s (empty STT + VAD). Require one STT word so "Stop." still barge-in,
    while empty echo does not. Do not disable resume_false_interruption.
    https://docs.livekit.io/agents/logic/turns/tuning/
    https://docs.livekit.io/reference/agents/turn-handling-options/#interruptionoptions
    """

    return TurnHandlingOptions(
        turn_detection="stt",
        endpointing={
            "mode": "dynamic",
            "min_delay": 0.5,
            "max_delay": 3.0,
        },
        interruption={
            "enabled": True,
            "min_duration": INTERRUPTION_MIN_DURATION_S,
            "min_words": INTERRUPTION_MIN_WORDS,
            "resume_false_interruption": True,
            "false_interruption_timeout": 1.5,
        },
        preemptive_generation={
            "enabled": True,
            "preemptive_tts": False,
        },
    )


def build_room_options() -> room_io.RoomOptions:
    """Optional ai-coustics AEC. Off by default — warmup pauses speech at turn start."""

    if not _truthy_env("JINX_AUDIO_ENHANCEMENT", default=False):
        return room_io.RoomOptions()
    return room_io.RoomOptions(
        audio_input=room_io.AudioInputOptions(
            noise_cancellation=ai_coustics.audio_enhancement(
                model=ai_coustics.EnhancerModel.QUAIL_VF_S,
            ),
        ),
    )


@server.rtc_session(agent_name="Jinx_3932", on_session_end=on_session_end)
async def entrypoint(ctx: JobContext) -> None:
    # Set before anything touches storage: every read below is scoped to it,
    # and tasks started later inherit this context.
    user_id = await _resolve_user_id(ctx)
    set_current_user(user_id)
    logger.info("[Jinx] Session user resolved as '%s'", user_id or "default")
    warning = ephemeral_storage_warning()
    if warning:
        logger.warning("[Jinx] %s", warning)

    try:
        await run_db(ensure_standing_memories)
    except Exception:
        logger.warning("Standing memories could not be saved", exc_info=True)

    important_memories = await run_db(get_important_memories, limit=10)
    inferred_count = await run_db(count_inferred_memories)

    try:
        bootstrap_capabilities()
    except Exception:
        logger.warning("[Jinx Capabilities] bootstrap failed", exc_info=True)

    apps_note = await connected_apps_context_live()
    memory_context = (
        build_memory_context(important_memories, inferred_count)
        + apps_note
        + capabilities_session_note()
    )

    action_gate = ActionGate()
    task_manager = TaskManager(resume=resume_background_work)
    reminder_manager = ReminderManager()
    bind_live_session(
        action_gate=action_gate,
        task_manager=task_manager,
        reminder_manager=reminder_manager,
    )
    leftover = MemoryCapture(persist=False)
    leftover_count = leftover.recover_turns()
    capture = MemoryCapture()

    session = AgentSession(
        stt=deepgram.STT(
            model="nova-3",
            language="en",
        ),
        llm=build_llm(),
        tts=build_tts(),
        turn_handling=build_turn_handling(),
        vad=None,
        # Deepgram Andromeda is the default voice. Expressive markup only
        # applies when Cartesia (or another Inference TTS) is primary.
        expressive=build_expressive_options(),
        # Raised so specialists can run longer research/action chains.
        max_tool_steps=12,
    )

    capture.bind_session(session)
    observer = SessionObserver.attach(session)
    bind_room(ctx.room)

    @session.on("conversation_item_added")
    def _on_conversation_item(event: Any) -> None:
        try:
            item = getattr(event, "item", None)
            turn = turn_from_conversation_item(item)
            if turn is not None:
                capture.note_turn(*turn)
            kind = str(getattr(item, "type", "") or "")
            if kind == "function_call":
                asyncio.create_task(publish_tools_started([item]))
                return
            role = getattr(item, "role", None)
            text = getattr(item, "text_content", None) or ""
            if role in ("user", "assistant") and str(text).strip():
                asyncio.create_task(publish_chat(role=str(role), text=str(text)))
        except Exception:
            logger.debug("Ignored conversation item", exc_info=True)

    @session.on("function_tools_executed")
    def _on_function_tools_executed(event: Any) -> None:
        try:
            calls = list(getattr(event, "function_calls", None) or [])
            outputs = list(getattr(event, "function_call_outputs", None) or [])
            if calls:
                asyncio.create_task(publish_tools_finished(calls, outputs))
        except Exception:
            logger.debug("Ignored function tools event", exc_info=True)

    # Extraction runs after the call, so it never delays a reply.
    async def _session_cleanup() -> None:
        try:
            observer.log_summary()
        except Exception:
            logger.warning("Session metrics summary failed", exc_info=True)

        try:
            findings = evaluate_transcript(turns_from_session(session))
            if findings:
                logger.warning(
                    "[Jinx Eval] %s transcript check(s) failed: %s",
                    len(findings),
                    "; ".join(f"{item.check}: {item.detail}" for item in findings[:5]),
                )
        except Exception:
            logger.warning("Session transcript eval failed", exc_info=True)

        try:
            await task_manager.shutdown()
        except Exception:
            logger.warning("Background task shutdown failed", exc_info=True)

        clear_live_session()
        clear_room()

        try:
            await capture.flush()
        except Exception:
            logger.warning("Memory capture failed at shutdown", exc_info=True)

        # A memory saved in the last seconds of the call still has an
        # embedding in flight; let it finish before the process goes away.
        try:
            await asyncio.wait_for(wait_for_pending(), timeout=10)
        except Exception:
            logger.warning("Pending embeddings did not finish", exc_info=True)

    ctx.add_shutdown_callback(_session_cleanup)

    # Memories saved before semantic search existed have no embedding yet.
    # Backfilling in the background makes them findable without delaying the
    # greeting or failing the session if the embedding API is unavailable.
    async def _backfill_embeddings() -> None:
        try:
            updated = await run_db(backfill_embeddings)
            if updated:
                logger.info("[Jinx Memory] Embedded %s older memories", updated)
        except Exception:
            logger.warning("Embedding backfill failed", exc_info=True)

    backfill_task = asyncio.create_task(_backfill_embeddings())
    backfill_task.add_done_callback(lambda _task: None)

    if leftover_count:

        async def _flush_leftover() -> None:
            try:
                leftover.bind_session(session)
                saved = await leftover.flush()
                logger.info(
                    "[Jinx Memory] Recovered %s buffered turns from a previous session",
                    leftover_count,
                )
                if saved:
                    logger.info(
                        "[Jinx Memory] Saved leftover conversation as %s memories",
                        saved,
                    )
            except Exception:
                logger.warning("Leftover capture flush failed", exc_info=True)

        leftover_task = asyncio.create_task(_flush_leftover())
        leftover_task.add_done_callback(lambda _task: None)

    await session.start(
        agent=CompanionAgent(
            instructions=JINX_INSTRUCTIONS + memory_context,
            action_gate=action_gate,
            task_manager=task_manager,
            reminder_manager=reminder_manager,
            memory_context=memory_context,
            greet_on_enter=True,
        ),
        room=ctx.room,
        room_options=build_room_options(),
    )

    try:
        attach_capability_bridge(ctx, session)
    except Exception:
        logger.warning("[Jinx Capabilities] LiveKit bridge failed", exc_info=True)

    async def _refresh_tools() -> None:
        agent = getattr(session, "current_agent", None)
        if agent is not None:
            from src.tools.registry import prune_disabled_tools

            await prune_disabled_tools(agent)

    bind_session_refresh(_refresh_tools)
    try:
        dash_url = await start_local_dashboard()
        if dash_url:
            logger.debug("[Jinx API] ready at %s", dash_url)
    except Exception:
        logger.warning("[Jinx API] failed to start", exc_info=True)


if __name__ == "__main__":
    cli.run_app(server)
