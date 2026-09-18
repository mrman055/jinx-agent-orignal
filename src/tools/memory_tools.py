"""Long-term memory tools for Jinx (mixin for agents)."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool

from src import memory as memory_store
from src.embedding_worker import schedule_backfill
from src.storage.db import run_db

logger = logging.getLogger("agent-Jinx_3932")


def _format_memory_line(item: dict) -> str:
    from src.memory_temporal import annotate_memory_record

    expiry = item.get("expires_at")
    expiry_bit = f", expires {expiry}" if expiry else ""
    source = item.get("source") or "user"
    inferred = ", inferred" if source == "auto" else ""
    text = annotate_memory_record(item)
    return (
        f"[{item['category']}/{item.get('memory_type', 'context')}] "
        f"Importance {item.get('importance', 3)}: "
        f"{text} "
        f"(memory ID {item['id']}{inferred}{expiry_bit})"
    )


class MemoryToolsMixin:
    """Memory-related @function_tool methods discovered by LiveKit Agent."""

    @function_tool
    async def jinx_recall(
        self,
        context: RunContext,
        query: str,
        category: str = "",
    ) -> str:
        """
        Search Jinx's persistent memory.

        Skip this on greetings, "how are you" check-ins, small talk, and
        unclear one-word transcripts. Use it only when the user asked to
        recall, remember, or talk about a stored fact.

        Optionally filter by category such as preference, project, goal, task,
        person, location, fact, experience, or general.
        """

        logger.info("[Jinx Memory] Searching: %s category=%s", query, category)

        try:
            memories = await run_db(
                memory_store.search_memories,
                query=query,
                limit=8,
                category=category or None,
            )

            if not memories:
                return f"I don't have any stored memories that match '{query}'."

            lines = [_format_memory_line(item) for item in memories]
            return "Relevant memories from Jinx's long-term memory:\n" + "\n".join(
                lines
            )

        except Exception as exc:
            logger.exception("Memory search failed")
            return f"I couldn't search my long-term memory right now. Error: {exc}"

    @function_tool
    async def jinx_remember(
        self,
        context: RunContext,
        memory: str,
        category: str = "general",
        importance: int = 3,
        memory_type: str = "",
        ttl_days: int = 0,
    ) -> str:
        """
        Save information to Jinx's persistent long-term memory.

        Categories: general, preference, project, goal, decision, person,
        location, task, experience, fact.

        Optional memory_type: fact, preference, project, task, experience,
        context.

        Optional ttl_days: if > 0, memory expires after that many days.
        Use this when the user explicitly asks Jinx to remember something.
        """

        logger.info(
            "[Jinx Memory] Saving: %s | category=%s | type=%s | importance=%s | ttl=%s",
            memory,
            category,
            memory_type,
            importance,
            ttl_days,
        )

        try:
            result = await run_db(
                memory_store.remember,
                # The user is waiting on this reply; the vector follows.
                embed=False,
                memory=memory,
                category=category,
                importance=importance,
                memory_type=memory_type or None,
                ttl_days=ttl_days if ttl_days and ttl_days > 0 else None,
            )
            logger.info("[Jinx Memory] Save result: %s", result)
            schedule_backfill()
            return result

        except Exception as exc:
            logger.exception("Memory save failed")
            return (
                f"I couldn't save that to my long-term memory right now. Error: {exc}"
            )

    @function_tool
    async def jinx_browse_memories(
        self,
        context: RunContext,
        scope: str = "recent",
        category: str = "",
        minimum_importance: int = 4,
    ) -> str:
        """
        List stored memories without searching for specific words.

        Do not use this for greetings, how-are-you check-ins, or unclear
        one-word transcripts. Use it when the user asked to review, list, or
        talk about what you already stored.

        scope options:
        - "recent": the most recently updated memories
        - "important": high-priority memories such as major goals, critical
          preferences, and key project decisions
        - "category": everything in one category, which requires `category`

        - "inferred": facts Jinx guessed from conversation and has not
          confirmed yet. Review these with jinx_review_memory.

        Categories: general, preference, project, goal, decision, person,
        location, task, experience, fact.

        Use jinx_recall instead when looking for a specific topic.
        """

        scope = str(scope or "recent").strip().lower()

        try:
            if scope == "recent":
                memories = await run_db(memory_store.get_recent_memories, limit=10)
                heading = "Recent long-term memories:"
                empty = "Jinx's long-term memory is currently empty."

            elif scope == "important":
                memories = await run_db(
                    memory_store.get_important_memories,
                    minimum_importance=minimum_importance,
                    limit=10,
                )
                heading = "High-importance long-term memories:"
                empty = "I don't currently have any high-importance memories stored."

            elif scope == "category":
                if not category.strip():
                    known = ", ".join(memory_store.list_memory_categories())
                    return f"I need a category name. Known categories: {known}."

                memories = await run_db(
                    memory_store.get_memories_by_category,
                    category=category,
                    limit=20,
                )
                heading = f"Memories in category '{category}':"
                empty = f"No memories found in category '{category}'."

            elif scope in {"inferred", "auto"}:
                memories = await run_db(memory_store.get_inferred_memories, limit=20)
                heading = "Inferred memories waiting for review:"
                empty = "There are no inferred memories waiting for review."

            else:
                return (
                    f"'{scope}' is not a valid scope. "
                    "Use recent, important, category, or inferred."
                )

            if not memories:
                return empty

            lines = [_format_memory_line(item) for item in memories]
            return heading + "\n" + "\n".join(lines)

        except Exception as exc:
            logger.exception("Memory browse failed")
            return f"I couldn't list those memories right now. Error: {exc}"

    @function_tool
    async def jinx_review_memory(
        self,
        context: RunContext,
        memory_id: int,
        action: str,
    ) -> str:
        """
        Keep or discard one inferred memory.

        action:
        - "keep": promote it to a permanent stated fact
        - "discard": delete this guess only. Stated memories still use
          jinx_forget and require confirmation.

        Use jinx_browse_memories with scope inferred to list candidates.
        """

        choice = str(action or "").strip().lower()
        if choice not in {"keep", "discard"}:
            return (
                "I can keep or discard an inferred memory. Use action keep or discard."
            )

        try:
            if choice == "keep":
                return await run_db(memory_store.keep_memory, memory_id=memory_id)

            deleted = await run_db(
                memory_store.discard_inferred_memory, memory_id=memory_id
            )
            if deleted:
                return f"Discarded inferred memory {memory_id}."
            return (
                f"I couldn't discard memory {memory_id}. It may not exist, or it is a "
                "fact you stated rather than a guess. Use jinx_forget for stated "
                "memories."
            )
        except Exception as exc:
            logger.exception("Memory review failed")
            return f"I couldn't review that memory right now. Error: {exc}"

    @function_tool
    async def jinx_set_memory_expiry(
        self,
        context: RunContext,
        memory_id: int,
        ttl_days: int = 0,
    ) -> str:
        """
        Set or clear expiry for a memory.

        Pass ttl_days > 0 to expire after that many days.
        Pass ttl_days = 0 to make the memory permanent again.
        """

        try:
            return await run_db(
                memory_store.set_memory_expiry,
                memory_id=memory_id,
                ttl_days=ttl_days if ttl_days > 0 else None,
            )
        except Exception as exc:
            logger.exception("Memory expiry update failed")
            return f"I couldn't update that memory expiry. Error: {exc}"

    @function_tool
    async def jinx_purge_expired_memories(
        self,
        context: RunContext,
    ) -> str:
        """
        Delete memories whose TTL has expired.

        Requires safety confirmation because it deletes in bulk.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is not None:
            block = gate.require_confirmation("jinx_purge_expired_memories", {})
            if block is not None:
                return block

        try:
            deleted = await run_db(memory_store.purge_expired_memories)
            if gate is not None:
                gate._audit_log(
                    "executed",
                    "jinx_purge_expired_memories",
                    {"deleted": deleted},
                )
            if deleted == 0:
                return "There were no expired memories to purge."
            return f"Purged {deleted} expired memor{'y' if deleted == 1 else 'ies'}."
        except Exception as exc:
            logger.exception("Expired memory purge failed")
            return f"I couldn't purge expired memories. Error: {exc}"

    @function_tool
    async def jinx_forget(
        self,
        context: RunContext,
        memory_id: int,
    ) -> str:
        """
        Delete a specific stored memory.

        Only use this when the user explicitly asks Jinx to forget it.
        Requires safety confirmation before deletion.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is not None:
            block = gate.require_confirmation(
                "jinx_forget",
                {"memory_id": memory_id},
            )
            if block is not None:
                return block

        try:
            deleted = await run_db(memory_store.forget_memory, memory_id=memory_id)

            if deleted:
                if gate is not None:
                    gate._audit_log(
                        "executed",
                        "jinx_forget",
                        {"memory_id": memory_id},
                    )
                return "That memory has been forgotten."

            return f"I couldn't find a stored memory with ID {memory_id}."

        except Exception as exc:
            logger.exception("Memory deletion failed")
            return f"I couldn't delete that memory right now. Error: {exc}"
