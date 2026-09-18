"""Keep Jinx from speaking a Gemini stub when the stream dies mid-sentence.

FallbackAdapter with retry_on_chunk_sent=False raises after the first tokens
so a retry cannot stitch a second copy of the same line. Those tokens still
reached TTS, which is why replies were cut off at "I'm doing really".

This wrapper holds audio until the first sentence (or a tool call, or the
stream ending). If the primary dies before that, the stub is dropped and the
fallback model starts a fresh reply.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncGenerator, Mapping
from dataclasses import replace
from typing import Any

from livekit.agents import llm
from livekit.agents.types import APIConnectOptions

from src.groq_fallback import groq_chat_kwargs

logger = __import__("logging").getLogger("agent-Jinx_3932")

_SENTENCE_END = re.compile(r"[.!?…][\"')\]]*\s*$")

# Client-side wait for Gemini's first speakable chunk on small talk only.
# Do not send this as Google's HTTP deadline — Google rejects timeouts under 10s.
# Tool turns pass timeout=None so Gmail is not handed to Groq.
PRIMARY_TTFT_SECONDS = 2.5


def chunk_text(chunk: Any) -> str:
    delta = getattr(chunk, "delta", None)
    return str(getattr(delta, "content", None) or "")


def chunk_has_tool_call(chunk: Any) -> bool:
    delta = getattr(chunk, "delta", None)
    return bool(getattr(delta, "tool_calls", None))


def ready_to_speak(
    text: str,
    *,
    has_tool_call: bool = False,
    stream_done: bool = False,
) -> bool:
    if has_tool_call:
        return True
    stripped = text.strip()
    if not stripped:
        return False
    if stream_done:
        return True
    if _SENTENCE_END.search(stripped):
        return True
    # Don't hold a long clause forever if the model never punctuates.
    return len(stripped) >= 80


def split_fallback_llms(activity_llm: Any) -> tuple[Any, Any | None]:
    """Use Google first. Return Groq separately so the prompt can be slimmed."""

    instances = getattr(activity_llm, "_llm_instances", None)
    if not instances:
        return activity_llm, None
    googles = [inst for inst in instances if "groq" not in type(inst).__module__]
    groq = next((inst for inst in instances if "groq" in type(inst).__module__), None)
    if not googles:
        return instances[0], groq
    return googles[0], groq


def partition_llm_chain(activity_llm: Any) -> tuple[list[Any], Any | None]:
    """Split a FallbackAdapter into Google/Inference models and optional Groq."""

    instances = getattr(activity_llm, "_llm_instances", None)
    if not instances:
        module = type(activity_llm).__module__
        if "groq" in module:
            return [], activity_llm
        return [activity_llm], None
    googles = [inst for inst in instances if "groq" not in type(inst).__module__]
    groq = next((inst for inst in instances if "groq" in type(inst).__module__), None)
    return googles, groq


def fallback_llm(activity_llm: Any) -> Any | None:
    return split_fallback_llms(activity_llm)[1]


def without_provider_retries(conn_options: Any | None) -> APIConnectOptions:
    """Fail over on the first 503/504 instead of retrying Gemini for seconds."""

    if conn_options is None:
        return APIConnectOptions(max_retry=0)
    try:
        return replace(conn_options, max_retry=0)
    except TypeError:
        return APIConnectOptions(max_retry=0)


async def stream_reply(
    primary: Any,
    fallback: Any | None,
    *,
    chat_kwargs: Mapping[str, Any],
    allow_groq: bool = False,
    memory_context: str = "",
    secondaries: list[Any] | None = None,
) -> AsyncGenerator[llm.ChatChunk | str, None]:
    """Speak Gemini first; optional second Google; Groq last with a slim prompt."""

    kwargs = dict(chat_kwargs)
    # Never sit through Google's 2s x 3 retries. Gemini 504s are common; waiting
    # made "remember" turns take 30s+.
    kwargs["conn_options"] = without_provider_retries(kwargs.get("conn_options"))
    google_models = [primary, *(secondaries or [])]
    use_groq = bool(allow_groq and fallback is not None)
    spoken = False
    last_error: BaseException | None = None

    for index, model in enumerate(google_models):
        hold_stub = index == 0
        timeout = PRIMARY_TTFT_SECONDS if (use_groq and index == 0) else None
        try:
            async for chunk in _stream_one(
                model,
                kwargs,
                hold_stub=hold_stub,
                first_chunk_timeout=timeout,
            ):
                spoken = True
                yield chunk
            return
        except Exception as error:
            last_error = error
            if spoken:
                return

    if not use_groq:
        if last_error is not None:
            raise last_error
        return

    logger.info(
        "[Jinx LLM] Gemini failed; failing over to Groq (%s)",
        getattr(fallback, "model", type(fallback).__name__),
    )
    groq_kwargs = groq_chat_kwargs(
        kwargs,
        tools=kwargs.get("tools"),
        memory_context=memory_context,
    )
    try:
        async for chunk in _stream_one(fallback, groq_kwargs, hold_stub=False):
            yield chunk
    except Exception as groq_error:
        if last_error is not None:
            raise groq_error from last_error
        raise

async def _stream_one(
    model: Any,
    chat_kwargs: dict[str, Any],
    *,
    hold_stub: bool,
    first_chunk_timeout: float | None = None,
) -> AsyncGenerator[llm.ChatChunk | str, None]:
    buffered: list[Any] = []
    flushed = False
    text = ""
    deadline = time.monotonic() + first_chunk_timeout if first_chunk_timeout else None
    async with model.chat(**chat_kwargs) as stream:
        iterator = stream.__aiter__()
        while True:
            try:
                if deadline is not None and not flushed:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(
                            f"primary LLM silent for {first_chunk_timeout}s"
                        )
                    chunk = await asyncio.wait_for(
                        iterator.__anext__(), timeout=remaining
                    )
                else:
                    chunk = await iterator.__anext__()
            except StopAsyncIteration:
                break
            except (TimeoutError, asyncio.TimeoutError):
                raise TimeoutError(
                    f"primary LLM silent for {first_chunk_timeout}s"
                ) from None

            if not hold_stub or flushed:
                yield chunk
                flushed = True
                continue

            buffered.append(chunk)
            text += chunk_text(chunk)
            if ready_to_speak(text, has_tool_call=chunk_has_tool_call(chunk)):
                flushed = True
                for item in buffered:
                    yield item
                buffered.clear()
        if not flushed:
            for item in buffered:
                yield item
