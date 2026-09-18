"""
Shared helpers for Jinx multi-agent handoffs.
"""

from __future__ import annotations

from typing import Any

from livekit.agents import llm

from src.agent_instructions import SAFETY_INSTRUCTIONS
from src.chat_window import trim_chat_context
from src.persona import JINX_INSTRUCTIONS, JINX_PERSONA_CORE
from src.safety.gate import ActionGate


def build_memory_context(
    important_memories: list[dict[str, Any]] | None = None,
    inferred_count: int = 0,
) -> str:
    """Session-start memory notes. Keep this short: it is on every request."""

    from src.memory_temporal import annotate_memory_record

    parts: list[str] = []
    if important_memories:
        memory_lines = [
            (
                f"- {annotate_memory_record(memory)} "
                f"(category: {memory['category']}, "
                f"importance: {memory['importance']})"
            )
            for memory in important_memories
        ]
        parts.append(
            "\n\nIMPORTANT LONG-TERM MEMORIES ABOUT VANDER AND THE PROJECT:\n"
            + "\n".join(memory_lines)
            + "\n\nUse these memories naturally when relevant. "
            "If a memory says a date has passed, do not treat it as still upcoming. "
            "Do not mention the memory system unless Vander asks about it."
        )
    if inferred_count > 0:
        noun = "fact" if inferred_count == 1 else "facts"
        parts.append(
            f"\n\nThere are {inferred_count} inferred {noun} waiting for review. "
            "If Vander asks what you picked up, browse inferred memories and "
            "keep or discard them with jinx_review_memory. Do not recite them "
            "unprompted."
        )
    return "".join(parts)


def copy_chat_for_handoff(chat_ctx: llm.ChatContext) -> llm.ChatContext:
    """Preserve recent conversation without the previous agent's system prompt."""

    copied = chat_ctx.copy(exclude_instructions=True)
    trim_chat_context(copied)
    return copied


def build_agent_instructions(
    *,
    role_instructions: str,
    memory_context: str = "",
    persona: str = "core",
) -> str:
    """
    Compose instructions for an agent.

    ``persona`` selects how much of the persona to include: "core" for
    specialists, "full" for the Companion, or "none" when the caller supplies
    its own persona text.

    Persona text is always first so Gemini can implicitly cache the stable
    prefix. Variable memories are appended after.
    """

    parts: list[str] = []
    if persona == "full":
        parts.append(JINX_INSTRUCTIONS)
    elif persona == "core":
        parts.append(JINX_PERSONA_CORE)
    parts.append(role_instructions)
    if "SAFETY AND CONFIRMATION" not in "".join(parts):
        parts.append(SAFETY_INSTRUCTIONS)
    if memory_context:
        parts.append(memory_context)
    return "\n".join(parts)


def resolve_action_gate(action_gate: ActionGate | None) -> ActionGate:
    return action_gate or ActionGate()


def handoff_kwargs(
    *,
    chat_ctx: llm.ChatContext | None,
    action_gate: ActionGate,
    memory_context: str,
) -> dict[str, Any]:
    """Common constructor kwargs passed across Jinx agents."""

    kwargs: dict[str, Any] = {
        "action_gate": action_gate,
        "memory_context": memory_context,
    }
    if chat_ctx is not None:
        kwargs["chat_ctx"] = copy_chat_for_handoff(chat_ctx)
    return kwargs
