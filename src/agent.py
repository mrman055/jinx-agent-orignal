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
load_dotenv(_PROJECT_ROOT / ".env.local")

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

from src.agents import CompanionAgent  # noqa: E402
from src.agents.context import build_memory_context  # noqa: E402
from src.apps_status import connected_apps_context  # noqa: E402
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
from src.standing import ensure_standing_memories  # noqa: E402
from src.storage import current_user_id, run_db, set_current_user  # noqa: E402
from src.storage.db import ephemeral_storage_warning  # noqa: E402
from src.tasks import TaskManager  # noqa: E402
from src.tasks.resume import resume_background_work  # noqa: E402
from src.thinking import live_voice_thinking_config  # noqa: E402
from src.voice import build_expressive_options, build_tts  # noqa: E402

# Backward-compatible alias used by existing tests and imports.
DefaultAgent = CompanionAgent

logger = logging.getLogger("agent-Jinx_3932")

# Short enough that a console run or an odd join order still greets promptly.
PARTICIPANT_WAIT_SECONDS = 5.0

# Text/reasoning/Composio tool-calling only. Gemini Flash does not support
# Gemini Live or native audio — STT/TTS stay on Deepgram (see src/voice.py).
# https://docs.livekit.io/agents/models/llm/gemini/
# 3.7 504s in live voice and starves TTS. 3.5 is the speaking model;
# 3.7 is backup if 3.5 fails. Not Groq — that model cannot share Gemini's
# tools, memory, or time/weather path.
# Do not default to LiveKit Inference openai/gpt-4o-mini — that quota is
# empty (inference_quota_exceeded) and mutes the session.
PRIMARY_LLM_MODEL = "gemini-3.5-flash"
DEFAULT_FALLBACK_LLM_MODEL = "gemini-3.7-flash"
# Google rejects deadlines under 10s. Stay at that floor so a stuck 3.7
# flash request fails over instead of sitting silent for 15s.
LLM_ATTEMPT_TIMEOUT_SECONDS = 10.0

server = AgentServer()


def _google_model_name(raw: str) -> str:
    """Accept ``gemini-3.5-flash`` or the older ``google/gemini-3.5-flash`` form."""

    name = raw.strip()
    if name.startswith("google/"):
        return name.split("/", 1)[1]
    return name


def _is_google_model(raw: str) -> bool:
    name = raw.strip().lower()
    return name.startswith("gemini") or name.startswith("google/")


def _resolve_fallback_model() -> str:
    """Gemini 3.7 by default. Explicit env wins. Groq is not used."""

    explicit = os.getenv("JINX_LLM_FALLBACK_MODEL")
    if explicit is not None:
        return explicit
    return DEFAULT_FALLBACK_LLM_MODEL


def _build_fallback_llm(model: str) -> llm.LLM | None:
    """Gemini 3.7 backup if 3.5 fails. Do not attach Groq."""

    name = model.strip()
    if not name:
        return None
    if _is_google_model(name):
        return google.LLM(
            model=_google_model_name(name),
            thinking_config=live_voice_thinking_config(),
        )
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


def build_llm() -> llm.LLM:
    """
    Gemini 3.5 Flash, with Gemini 3.7 Flash if 3.5 fails.

    Partial speech is not retried on another model (that stitched sentences).
    Set JINX_LLM_FALLBACK_MODEL to an empty string to disable this.
    https://docs.livekit.io/agents/models/llm/gemini/
    """

    primary = google.LLM(
        model=PRIMARY_LLM_MODEL,
        thinking_config=live_voice_thinking_config(),
    )

    fallback_model = _resolve_fallback_model()
    fallback = _build_fallback_llm(fallback_model)
    if fallback is None:
        return primary

    logger.info(
        "LLM primary=%s fallback=%s (%s)",
        PRIMARY_LLM_MODEL,
        getattr(fallback, "model", fallback_model),
        type(fallback).__module__,
    )
    return llm.FallbackAdapter(
        [primary, fallback],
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
INTERRUPTION_MIN_DURATION_S = 0.5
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
        turn_detection=inference.TurnDetector(),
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
        },
        preemptive_generation={
            "enabled": True,
            "preemptive_tts": False,
        },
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

    memory_context = (
        build_memory_context(important_memories, inferred_count)
        + connected_apps_context()
        + capabilities_session_note()
    )

    action_gate = ActionGate()
    task_manager = TaskManager(resume=resume_background_work)
    reminder_manager = ReminderManager()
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
        vad=inference.VAD(),
        # Deepgram Andromeda is the default voice. Expressive markup only
        # applies when Cartesia (or another Inference TTS) is primary.
        expressive=build_expressive_options(),
        # Raised so specialists can run longer research/action chains.
        max_tool_steps=12,
    )

    capture.bind_session(session)
    observer = SessionObserver.attach(session)

    @session.on("conversation_item_added")
    def _on_conversation_item(event: Any) -> None:
        try:
            turn = turn_from_conversation_item(getattr(event, "item", None))
            if turn is None:
                return
            capture.note_turn(*turn)
        except Exception:
            logger.debug("Ignored conversation item", exc_info=True)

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
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=ai_coustics.audio_enhancement(
                    model=ai_coustics.EnhancerModel.QUAIL_VF_S,
                ),
            ),
        ),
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
            logger.info("[Jinx] Capability dashboard: %s", dash_url)
    except Exception:
        logger.warning("[Jinx Capabilities] dashboard failed to start", exc_info=True)


if __name__ == "__main__":
    cli.run_app(server)
