"""Fast social turns, slower thinking, and ask-to-repeat on bad STT."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import AsyncGenerator
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from livekit.agents import Agent, llm
from livekit.agents.types import NOT_GIVEN, FlushSentinel
from livekit.agents.voice.agent import ModelSettings

from src.chat_window import max_spoken_turns, spoken_turn_count, trim_chat_context
from src.clarity import rewrite_likely_stt
from src.groq_fallback import build_groq_llm, canned_schedule_reply, groq_chat_kwargs
from src.llm_failover import partition_llm_chain, stream_reply
from src.safety.policy import (
    _is_reversible_spotify_playback,
    _normalize,
    _tokens,
)
from src.task_assurance import TASK_ASSURANCE_HINT, start_turn_acknowledgement
from src.thinking import (
    MEDIUM_PLAN,
    SIMPLE_PLAN,
    TurnPlan,
    apply_thinking_config,
    extra_kwargs_for,
    plan_as_speech,
    plan_turn,
)
from src.tts_reconnect import leftover_after_drop

logger = logging.getLogger("agent-Jinx_3932")


@dataclass(frozen=True)
class LLMCall:
    canned_reply: str | None
    tools: list[Any]
    tool_choice: Any
    extra_kwargs: dict[str, Any]


def _write_message_text(message: object, text: str) -> None:
    """Put the corrected transcript where the LLM will actually read it."""

    content = getattr(message, "content", None)
    if isinstance(content, list):
        message.content = [text]
        return
    with suppress(Exception):
        message.text_content = text


def _read_message_text(message: object) -> str:
    text = str(getattr(message, "text_content", None) or "").strip()
    if text:
        return text
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [str(part).strip() for part in content if str(part).strip()]
        return " ".join(parts).strip()
    return ""


def latest_user_text(chat_ctx: object) -> str:
    """Current user utterance, including the partial used for preemptive LLM."""

    for item in reversed(_chat_items(chat_ctx)):
        if getattr(item, "role", None) != "user":
            continue
        text = _read_message_text(item)
        if text:
            return text
    return ""


def resolve_turn_plan(chat_ctx: object, pending: TurnPlan | None = None) -> TurnPlan:
    """Plan from the latest user text so preemptive calls are not stale."""

    latest = latest_user_text(chat_ctx)
    if latest:
        return plan_turn(latest)
    return pending or MEDIUM_PLAN


def suppress_repeat_loop(
    plan: TurnPlan, *, already_asked: bool, text: str = ""
) -> TurnPlan:
    """Ask to repeat at most once. Later fragments are treated as real speech."""

    if plan.canned_reply and already_asked:
        return plan_as_speech(text)
    return plan


def llm_call_for_plan(plan: TurnPlan, tools: list[Any] | None = None) -> LLMCall:
    """Translate a turn plan into LLM-node arguments."""

    if plan.canned_reply:
        return LLMCall(
            canned_reply=plan.canned_reply,
            tools=[],
            tool_choice="none",
            extra_kwargs=extra_kwargs_for(plan.thinking_level),
        )

    use_tools = bool(plan.use_tools)
    return LLMCall(
        canned_reply=None,
        tools=list(tools or []) if use_tools else [],
        tool_choice="auto" if use_tools else "none",
        extra_kwargs=extra_kwargs_for(plan.thinking_level),
    )


_FAILED_MARKERS = (
    "tool_failed",
    "tool_cancelled",
    "confirmation_required",
    "unauthorized",
    "not connected",
    "internal error",
)


def _chat_items(chat_ctx: object) -> list[Any]:
    items = getattr(chat_ctx, "items", None)
    if items is None:
        return []
    return list(items)


def _is_spoken_item(item: object) -> bool:
    kind = str(getattr(item, "type", "") or "")
    if kind in {"function_call", "function_call_output"}:
        return False
    role = str(getattr(item, "role", "") or "")
    return role in {"user", "assistant"}


def _item_type(item: object) -> str:
    return str(getattr(item, "type", "") or "")


def _tool_output_name(chat_ctx: object, item: object) -> str:
    """MCP results often omit name on FunctionCallOutput. Match the call_id."""

    name = str(getattr(item, "name", "") or "")
    if name:
        return name
    call_id = str(getattr(item, "call_id", "") or "")
    if not call_id:
        return ""
    for other in _chat_items(chat_ctx):
        if _item_type(other) != "function_call":
            continue
        if str(getattr(other, "call_id", "") or "") == call_id:
            return str(getattr(other, "name", "") or "")
    return ""


def _is_gmail_fetch(tool_name: str) -> bool:
    name = _normalize(tool_name)
    return "gmail" in name and "fetch" in name


def last_tool_outputs(chat_ctx: object) -> list[Any]:
    """Tool outputs from the current round, not an earlier lookup.

    A later user or assistant message means those results were already
    spoken. Replaying them made weather stick after Spotify and follow-ups.
    """

    outputs: list[Any] = []
    saw_output = False
    for item in reversed(_chat_items(chat_ctx)):
        kind = _item_type(item)
        if kind == "function_call_output":
            saw_output = True
            outputs.append(item)
            continue
        if kind == "function_call" and saw_output:
            continue
        if _is_spoken_item(item):
            if not saw_output:
                return []
            break
        if saw_output:
            break
    outputs.reverse()
    return outputs


def is_tool_followup(chat_ctx: object) -> bool:
    return bool(last_tool_outputs(chat_ctx))


def _output_failed(item: object) -> bool:
    if bool(getattr(item, "is_error", False)):
        return True
    text = str(getattr(item, "output", "") or "").lower()
    return any(marker in text for marker in _FAILED_MARKERS)


def _canned_playback_line(tool_name: str) -> str | None:
    tokens = _tokens(_normalize(tool_name))
    if not _is_reversible_spotify_playback(tokens):
        return None
    if "currently" in tokens or "search" in tokens:
        return None
    if "playing" in tokens and "get" in tokens:
        return None
    if "pause" in tokens or "stop" in tokens:
        return "Music paused."
    if "skip" in tokens or "next" in tokens:
        return "Skipped."
    if "previous" in tokens or "prev" in tokens:
        return "Went back."
    if tokens & {"play", "resume", "start", "playback"}:
        return "Playing."
    return None


def _canned_lookup_line(tool_name: str, output: str) -> str | None:
    name = _normalize(tool_name)
    if name.startswith("transfer_to_"):
        return ""
    if _is_gmail_fetch(tool_name):
        return _spoken_gmail_line(output)
    return None


_GMAIL_LABEL_RE = re.compile(
    r"(?<![a-z])(from|subject|date|preview)\s*:\s*",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMOJI_RE = re.compile(
    "[\U0001f300-\U0001faff\U00002700-\U000027bf\U0001f1e0-\U0001f1ff]+",
    flags=re.UNICODE,
)
_PROMO_MARKERS = (
    "discount",
    "coupon",
    "promo",
    "offer",
    "% off",
    "percent off",
    "sale code",
    "discount code",
)
_UNKNOWN_SENDER = "(unknown sender)"
_NO_SUBJECT = "(no subject)"


def _parse_gmail_fields(output: str) -> dict[str, str]:
    """Read From/Subject/Date/Preview from newline or single-line payloads."""

    text = str(output or "")
    matches = list(_GMAIL_LABEL_RE.finditer(text))
    fields: dict[str, str] = {}
    for index, match in enumerate(matches):
        key = match.group(1).lower()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        fields[key] = text[start:end].strip()
    return fields


def _speech_clean(text: str) -> str:
    cleaned = _URL_RE.sub(" ", text)
    cleaned = _EMOJI_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned.strip().strip('"').strip("'")


def _clean_sender(raw: str) -> str:
    text = _speech_clean(raw)
    if "<" in text:
        text = text.split("<", 1)[0].strip().strip('"').strip("'")
    if "@" in text and " " in text:
        text = text.split("@", 1)[0].strip()
    return text


def _clean_subject(raw: str) -> str:
    text = _speech_clean(raw)
    if len(text) > 80:
        text = text[:77].rstrip() + "…"
    return text


def _looks_promo(subject: str, preview: str) -> bool:
    blob = f"{subject} {preview}".lower()
    return any(marker in blob for marker in _PROMO_MARKERS)


def _spoken_gmail_line(output: str) -> str:
    """Short spoken inbox summary. Never read the raw tool dump or URLs."""

    fields = _parse_gmail_fields(output)
    sender = _clean_sender(fields.get("from", ""))
    subject = _clean_subject(fields.get("subject", ""))
    preview = fields.get("preview", "")
    if sender.lower() in {"", _UNKNOWN_SENDER} or "http" in sender.lower():
        sender = ""
    if subject.lower() in {"", _NO_SUBJECT} or "http" in subject.lower():
        subject = ""

    parts: list[str] = []
    if sender:
        parts.append(f"Your latest email is from {sender}.")
    if subject:
        parts.append(f"The subject is '{subject}'.")
    if _looks_promo(subject, preview):
        parts.append("It looks like a promotional email with a discount code.")
    if parts:
        parts.append("Would you like me to read more?")
        spoken = " ".join(parts)
        if len(spoken) > 280:
            return spoken[:277].rstrip() + "…"
        return spoken
    if str(output or "").strip():
        return "I checked your inbox."
    return "I couldn't find a recent email."


def canned_tool_followup(chat_ctx: object) -> str | None:
    """Skip a second Gemini round after a successful lookup or playback.

    Gmail fetch always speaks the inbox line. Sending that dump back to
    Gemini 3.5 or 3.7 is what hung the session after the tool already
    succeeded.
    """

    outputs = last_tool_outputs(chat_ctx)
    if not outputs:
        return None
    lines: list[str] = []
    gmail_line: str | None = None
    unknown = False
    for item in outputs:
        if _output_failed(item):
            return None
        name = _tool_output_name(chat_ctx, item)
        output = str(getattr(item, "output", "") or "")
        if _is_gmail_fetch(name):
            gmail_line = _spoken_gmail_line(output)
            lines.append(gmail_line)
            continue
        line = _canned_playback_line(name)
        if line is None:
            line = _canned_lookup_line(name, output)
        if line is None:
            unknown = True
            continue
        lines.append(line)
    if gmail_line:
        return gmail_line
    if unknown or not lines:
        return None
    return next((line for line in reversed(lines) if line), "")


class TurnPolicyMixin:
    """Shared by Companion, Research, and Apps so every mode respects speed."""

    _pending_turn: TurnPlan = MEDIUM_PLAN
    _asked_to_repeat: bool = False

    def _repeat_already_asked(self) -> bool:
        state = getattr(self, "_session_state", None)
        if state is not None:
            return bool(state.asked_to_repeat)
        return bool(getattr(self, "_asked_to_repeat", False))

    def _mark_asked_to_repeat(self) -> None:
        self._asked_to_repeat = True
        state = getattr(self, "_session_state", None)
        if state is not None:
            state.asked_to_repeat = True

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        text = _read_message_text(new_message) if new_message is not None else ""
        cleaned = rewrite_likely_stt(text)
        if cleaned != text and new_message is not None:
            _write_message_text(new_message, cleaned)
        # Only persist a trim when history actually shrank. update_chat_ctx on
        # every turn can invalidate preemptive LLM/TTS and add a second wait.
        if turn_ctx is not None and spoken_turn_count(turn_ctx) > max_spoken_turns():
            trim_chat_context(turn_ctx)
            await self.update_chat_ctx(turn_ctx)
        self._pending_turn = plan_turn(cleaned)
        ack = start_turn_acknowledgement(self, cleaned)
        if ack and turn_ctx is not None and hasattr(turn_ctx, "add_message"):
            turn_ctx.add_message(role="system", content=TASK_ASSURANCE_HINT)

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncGenerator[llm.ChatChunk | str | FlushSentinel, None]:
        pending = getattr(self, "_pending_turn", None) or MEDIUM_PLAN
        latest = latest_user_text(chat_ctx)
        plan = resolve_turn_plan(chat_ctx, pending)
        already_asked = self._repeat_already_asked()
        plan = suppress_repeat_loop(plan, already_asked=already_asked, text=latest)
        call = llm_call_for_plan(plan, tools=tools)

        if call.canned_reply:
            self._mark_asked_to_repeat()
            self._pending_turn = SIMPLE_PLAN
            yield call.canned_reply
            return

        schedule = canned_schedule_reply(latest)
        if schedule:
            self._pending_turn = SIMPLE_PLAN
            yield schedule
            return

        followup = canned_tool_followup(chat_ctx)
        if followup is not None:
            self._pending_turn = SIMPLE_PLAN
            if followup:
                yield followup
            return

        activity = self._get_activity_or_raise()
        assert activity.llm is not None, "llm_node called but no LLM node is available"
        assert isinstance(activity.llm, llm.LLM), (
            "llm_node should only be used with LLM (non-multimodal/realtime APIs) nodes"
        )

        thinking_level = None if is_tool_followup(chat_ctx) else plan.thinking_level
        apply_thinking_config(activity.llm, thinking_level)
        trim_chat_context(chat_ctx)

        tool_choice = call.tool_choice
        if model_settings is not None and plan.use_tools:
            settings_choice = getattr(model_settings, "tool_choice", NOT_GIVEN)
            if settings_choice != NOT_GIVEN:
                tool_choice = settings_choice

        activity_llm = activity.llm
        conn_options = activity.session.conn_options.llm_conn_options
        chat_kwargs = {
            "chat_ctx": chat_ctx,
            "tools": call.tools,
            "tool_choice": tool_choice,
            "conn_options": conn_options,
        }
        googles, groq = partition_llm_chain(activity_llm)
        if groq is None:
            groq = build_groq_llm()
        prefer_groq = os.getenv("JINX_LLM_PREFER_GROQ", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        # Gemini free-tier 429s hang ~45s inside Google's client. When prefer_groq
        # is on, skip Google and speak through a slimmed Groq prompt immediately.
        if prefer_groq:
            if groq is None:
                logger.error(
                    "[Jinx LLM] prefer_groq is on but Groq LLM is unavailable; "
                    "check JINX_USE_GROQ and GROQ_API_KEY"
                )
            else:
                logger.info(
                    "[Jinx LLM] prefer_groq — using %s only this turn",
                    getattr(groq, "model", "?"),
                )
                # Pass the full agent tool list — call.tools is empty on
                # "simple" follow-ups like "Check Accra." after a weather ask.
                groq_kwargs = groq_chat_kwargs(
                    chat_kwargs,
                    tools=tools,
                    memory_context=getattr(self, "_memory_context", "") or "",
                )
                async for chunk in stream_reply(
                    groq,
                    None,
                    chat_kwargs=groq_kwargs,
                    allow_groq=False,
                ):
                    yield chunk
                return

        primary = googles[0] if googles else activity_llm
        secondaries = googles[1:] if len(googles) > 1 else []
        if groq is None and os.getenv("GROQ_API_KEY", "").strip():
            logger.warning(
                "[Jinx LLM] GROQ_API_KEY is set but Groq was not attached; "
                "Gemini failures will mute the turn"
            )
        else:
            logger.info(
                "[Jinx LLM] turn models google=%s groq=%s",
                [getattr(m, "model", "?") for m in ([primary] + secondaries)],
                getattr(groq, "model", None) if groq else None,
            )
        async for chunk in stream_reply(
            primary,
            groq,
            chat_kwargs=chat_kwargs,
            allow_groq=groq is not None,
            secondaries=secondaries,
            memory_context=getattr(self, "_memory_context", "") or "",
        ):
            yield chunk

    async def tts_node(
        self,
        text: Any,
        model_settings: ModelSettings,
    ) -> AsyncGenerator[Any, None]:
        """Speak through Deepgram, then finish leftover text if the socket drops."""

        pushed: list[str] = []
        audio_duration = 0.0

        async def _capture() -> AsyncGenerator[Any, None]:
            async for chunk in text:
                pushed.append(str(chunk))
                yield chunk

        try:
            async for frame in Agent.default.tts_node(self, _capture(), model_settings):
                audio_duration += float(getattr(frame, "duration", 0.0) or 0.0)
                yield frame
        except Exception as error:
            leftover = leftover_after_drop("".join(pushed), audio_duration, error)
            if not leftover:
                raise
            activity = self._get_activity_or_raise()
            tts = getattr(activity, "tts", None)
            if tts is None:
                raise
            conn_options = activity.session.conn_options.tts_conn_options
            async for audio in tts.synthesize(leftover, conn_options=conn_options):
                frame = getattr(audio, "frame", audio)
                yield frame
