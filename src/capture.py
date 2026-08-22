"""Automatic memory capture from conversation.

Jinx should not need to be told "remember this" to know that your sister is
called Ama. This module buffers what was said and, away from the reply path,
asks the model which durable facts are worth keeping.

Two rules shape the design:

- Extraction never runs while the user is waiting for a reply. Turns are
  buffered cheaply and processed on flush.
- Anything that looks like a credential is discarded before it is stored,
  because a system that quietly writes down secrets is worse than one that
  forgets.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from src.memory import remember
from src.storage.db import resolve_data_dir, run_db

logger = logging.getLogger("agent-Jinx_3932")

BUFFER_FILENAME = "capture_buffer.json"


def buffer_path() -> Path:
    return resolve_data_dir() / BUFFER_FILENAME


def _read_buffer() -> list[str]:
    path = buffer_path()
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("Could not read capture buffer", exc_info=True)
        return []
    if not isinstance(payload, list):
        return []
    return [str(item) for item in payload if str(item).strip()]


def _write_buffer(turns: list[str]) -> None:
    path = buffer_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(turns), encoding="utf-8")


def _clear_buffer_file() -> None:
    path = buffer_path()
    if path.exists():
        path.unlink()


Extractor = Callable[[str], Awaitable[list[dict[str, Any]]]]

# Facts Jinx infers are held to a lower importance than ones you dictated.
AUTO_IMPORTANCE = 3

MAX_BUFFERED_TURNS = 40
MAX_FACTS_PER_FLUSH = 5

# A greeting and a goodbye carry nothing worth an extraction call.
MIN_TURNS_FOR_CAPTURE = 4

_SECRET_PATTERNS = (
    r"\bapi[_\s-]?key\b",
    r"\baccess[_\s-]?token\b",
    r"\brefresh[_\s-]?token\b",
    r"\bpassword\b",
    r"\bpassphrase\b",
    r"\bsecret\b",
    r"\bcredential",
    r"\bseed[_\s-]?phrase\b",
    r"\bsk-[a-z0-9]{8,}",
    r"\b[a-z0-9]{32,}\b",
)

EXTRACTION_PROMPT = """\
Read this conversation and list durable facts worth remembering long term
about the user.

Include only stable information such as relationships, preferences, ongoing
projects, goals, constraints, important decisions, and how the user wants
Jinx to behave (speed, connected apps, confirmation, what to remember).

Exclude:
- passwords, keys, tokens, or any credential
- one-off details with no future value
- trivia the user only asked about and never stated a preference on

Reply with a JSON array. Each item must have "memory" (one clear sentence in
the third person) and "category" (one of: preference, project, goal, decision,
person, location, task, experience, fact, general).

Reply with [] if nothing is worth keeping.

Conversation:
{transcript}
"""


def looks_like_a_secret(text: str) -> bool:
    lowered = str(text).lower()
    return any(re.search(pattern, lowered) for pattern in _SECRET_PATTERNS)


def turn_from_conversation_item(item: Any) -> tuple[str, str] | None:
    """
    Read a spoken turn from a LiveKit chat item.

    Handoff markers and tool calls do not have ``text_content``. Accessing
    that attribute directly raises AttributeError and used to crash the
    conversation_item_added emitter during startup.
    """

    if item is None:
        return None
    role = str(getattr(item, "role", "") or "").strip()
    text = str(getattr(item, "text_content", None) or "").strip()
    if not role or not text:
        return None
    return role, text


class MemoryCapture:
    """Buffers conversation and turns it into long-term memories."""

    def __init__(
        self,
        *,
        extract: Extractor | None = None,
        min_turns: int = MIN_TURNS_FOR_CAPTURE,
        persist: bool = True,
    ) -> None:
        self._extract = extract
        self._min_turns = min_turns
        self._persist = persist
        self._turns: list[str] = []
        self._session: Any = None

    def bind_session(self, session: Any) -> None:
        self._session = session

    @property
    def pending_turns(self) -> int:
        return len(self._turns)

    def note_turn(self, role: str, text: str) -> None:
        """Record one conversation turn. Cheap by design."""

        text = str(text or "").strip()
        if not text:
            return

        self._turns.append(f"{role}: {text}")
        if len(self._turns) > MAX_BUFFERED_TURNS:
            del self._turns[:-MAX_BUFFERED_TURNS]
        self._checkpoint()

    def _checkpoint(self) -> None:
        if not self._persist:
            return
        try:
            if self._turns:
                _write_buffer(self._turns)
            else:
                _clear_buffer_file()
        except OSError:
            logger.warning("Could not persist capture buffer", exc_info=True)

    def recover_turns(self) -> int:
        """Reload turns left behind by a force-killed session."""

        loaded = _read_buffer()
        _clear_buffer_file()
        if loaded:
            self._turns = loaded
        return len(self._turns)

    async def flush(self) -> int:
        """Extract and save memories from the buffered conversation."""

        if not self._turns:
            return 0

        if len(self._turns) < self._min_turns:
            # Too little was said to be worth an extraction call. Clear the
            # buffer anyway so it is not reprocessed later.
            self._turns = []
            self._checkpoint()
            return 0

        transcript = "\n".join(self._turns)
        extractor = self._extract or self._default_extractor
        try:
            facts = await extractor(transcript)
        except Exception:
            logger.warning("Memory extraction failed", exc_info=True)
            return 0

        self._turns = []
        self._checkpoint()

        saved = 0
        for fact in facts[:MAX_FACTS_PER_FLUSH]:
            text = str((fact or {}).get("memory", "")).strip()
            if not text or looks_like_a_secret(text):
                continue

            category = str((fact or {}).get("category", "general")).strip() or "general"
            try:
                await run_db(
                    remember,
                    text,
                    category,
                    AUTO_IMPORTANCE,
                    source="auto",
                )
                saved += 1
            except Exception:
                logger.warning("Could not save an auto-captured memory", exc_info=True)

        if saved:
            logger.info("[Jinx Memory] Captured %s memories from conversation", saved)

        return saved

    async def _default_extractor(self, transcript: str) -> list[dict[str, Any]]:
        """Ask the session's own LLM which facts are worth keeping."""

        if self._session is None:
            return []

        model = getattr(self._session, "llm", None)
        if model is None:
            return []

        from livekit.agents import llm as livekit_llm

        chat_ctx = livekit_llm.ChatContext.empty()
        chat_ctx.add_message(
            role="user",
            content=EXTRACTION_PROMPT.format(transcript=transcript),
        )

        chunks: list[str] = []
        async with model.chat(chat_ctx=chat_ctx) as stream:
            async for chunk in stream:
                delta = getattr(chunk, "delta", None)
                if delta is not None and delta.content:
                    chunks.append(delta.content)

        return _parse_facts("".join(chunks))


def _parse_facts(raw: str) -> list[dict[str, Any]]:
    """Pull a JSON array out of a model reply that may be wrapped in prose."""

    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not match:
        return []

    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []

    if not isinstance(parsed, list):
        return []

    return [item for item in parsed if isinstance(item, dict)]
