"""Proactive reminder tools for Jinx (mixin)."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool

logger = logging.getLogger("agent-Jinx_3932")


class ProactiveToolsMixin:
    """Session reminder scheduling and cancellation."""

    @function_tool
    async def jinx_set_reminder(
        self,
        context: RunContext,
        message: str,
        delay_minutes: float = 0,
        delay_seconds: float = 0,
    ) -> str:
        """
        Schedule a reminder. It survives hanging up: if it comes due while
        you are away, Jinx will tell you at the start of the next call.

        Prefer delay_minutes for normal use. delay_seconds is available for
        short timers. Jinx will speak when the reminder is due, if you are
        still in the conversation.
        """

        manager = getattr(self, "_reminder_manager", None)
        if manager is None:
            return "Reminder manager is not available in this session."

        total_seconds = float(delay_seconds or 0)
        if delay_minutes and float(delay_minutes) > 0:
            total_seconds += float(delay_minutes) * 60.0

        if total_seconds <= 0:
            return "I need a positive delay_minutes or delay_seconds value."

        try:
            reminder = manager.schedule(
                message=message,
                delay_seconds=total_seconds,
            )
        except ValueError as exc:
            return str(exc)
        except Exception as exc:
            logger.exception("Reminder schedule failed")
            return f"I couldn't schedule that reminder. Error: {exc}"

        human = (
            f"{delay_minutes:g} minute(s)"
            if delay_minutes and float(delay_minutes) > 0
            else f"{total_seconds:g} second(s)"
        )
        return f"Reminder scheduled (id {reminder.id}) in {human}: {reminder.message}"

    @function_tool
    async def jinx_list_reminders(
        self,
        context: RunContext,
    ) -> str:
        """List scheduled and recently fired reminders, including ones from earlier calls."""

        manager = getattr(self, "_reminder_manager", None)
        if manager is None:
            return "Reminder manager is not available in this session."

        items = manager.list_reminders()
        if not items:
            return "There are no reminders saved."

        lines = [
            f"- [{item.status.value}] {item.id}: {item.message} (due {item.due_at})"
            for item in items[:20]
        ]
        return "Reminders:\n" + "\n".join(lines)

    @function_tool
    async def jinx_cancel_reminder(
        self,
        context: RunContext,
        reminder_id: str,
    ) -> str:
        """Cancel a scheduled reminder by id."""

        manager = getattr(self, "_reminder_manager", None)
        if manager is None:
            return "Reminder manager is not available in this session."

        try:
            return await manager.cancel(reminder_id)
        except Exception as exc:
            logger.exception("Reminder cancel failed")
            return f"I couldn't cancel that reminder. Error: {exc}"
