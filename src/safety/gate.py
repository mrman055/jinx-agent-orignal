"""Action confirmation gate and audit log for consequential tools."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.safety.policy import RiskLevel, classify_tool_name
from src.storage.identity import current_user_id

logger = logging.getLogger("agent-Jinx_3932")

# Agent containers have ephemeral disks, so the durable audit trail is the log
# stream itself: one JSON object per event, ready for a LiveKit log drain.
audit_logger = logging.getLogger("jinx.audit")


@dataclass
class PendingAction:
    token: str
    tool_name: str
    arguments: dict[str, Any]
    fingerprint: str
    created_at: str
    summary: str


@dataclass
class AuditEntry:
    event: str
    tool_name: str
    arguments: dict[str, Any]
    timestamp: str
    detail: str = ""
    user_id: str = ""


@dataclass
class ActionGate:
    """
    Session-scoped gate for consequential tool calls.

    Flow for CONFIRM tools:
    1. First invocation is blocked; a pending token is created.
    2. User verbally confirms; agent calls jinx_confirm_pending_action(token).
    3. Fingerprint is marked confirmed once; the tool may be retried once.
    """

    mode: str = field(default_factory=lambda: os.getenv("JINX_SAFETY_MODE", "normal"))
    _pending: dict[str, PendingAction] = field(default_factory=dict)
    _confirmed_fingerprints: set[str] = field(default_factory=set)
    _audit: list[AuditEntry] = field(default_factory=list)

    def classify(self, tool_name: str) -> RiskLevel:
        if self.mode == "off":
            return RiskLevel.SAFE
        if self.mode == "strict":
            level = classify_tool_name(tool_name)
            # In strict mode, unknown/safe external still confirm unless native jinx_*.
            if level == RiskLevel.SAFE and not tool_name.lower().startswith("jinx_"):
                return RiskLevel.CONFIRM
            return level
        return classify_tool_name(tool_name)

    @staticmethod
    def fingerprint(tool_name: str, arguments: dict[str, Any] | None) -> str:
        payload = {
            "tool": tool_name,
            "arguments": arguments or {},
        }
        raw = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _audit_log(
        self,
        event: str,
        tool_name: str,
        arguments: dict[str, Any] | None,
        detail: str = "",
    ) -> None:
        entry = AuditEntry(
            event=event,
            tool_name=tool_name,
            arguments=dict(arguments or {}),
            timestamp=datetime.now(timezone.utc).isoformat(),
            detail=detail,
            user_id=current_user_id(),
        )
        self._audit.append(entry)

        # Argument names are recorded but not their values, which routinely
        # contain message bodies, recipients, and other personal content.
        audit_logger.info(
            json.dumps(
                {
                    "event": entry.event,
                    "tool": entry.tool_name,
                    "user_id": entry.user_id,
                    "argument_keys": sorted(entry.arguments),
                    "detail": entry.detail,
                    "timestamp": entry.timestamp,
                },
                default=str,
            )
        )

    def audit_entries(self) -> list[AuditEntry]:
        return list(self._audit)

    def require_confirmation(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> str | None:
        """
        Return a block message if the tool must not run yet, else None.
        """

        arguments = dict(arguments or {})
        level = self.classify(tool_name)

        if level == RiskLevel.SAFE:
            return None

        if level == RiskLevel.BLOCKED:
            self._audit_log("blocked", tool_name, arguments, "policy blocked")
            return (
                "BLOCKED: This action is not allowed by Jinx safety policy. "
                "Tell the user it cannot be performed."
            )

        fp = self.fingerprint(tool_name, arguments)
        if fp in self._confirmed_fingerprints:
            # One-shot authorization for this exact tool + arguments.
            self._confirmed_fingerprints.discard(fp)
            self._audit_log("allowed_after_confirm", tool_name, arguments, fp[:8])
            return None

        # Reuse an existing pending token for the same fingerprint if present.
        for pending in self._pending.values():
            if pending.fingerprint == fp:
                self._audit_log(
                    "confirm_required_reuse", tool_name, arguments, pending.token
                )
                return self._block_message(pending)

        token = secrets.token_hex(4)
        summary = self._summarize(tool_name, arguments)
        pending = PendingAction(
            token=token,
            tool_name=tool_name,
            arguments=arguments,
            fingerprint=fp,
            created_at=datetime.now(timezone.utc).isoformat(),
            summary=summary,
        )
        self._pending[token] = pending
        self._audit_log("confirm_required", tool_name, arguments, token)
        return self._block_message(pending)

    def confirm(self, token: str) -> str:
        pending = self._pending.pop(token.strip(), None)
        if pending is None:
            return (
                "I couldn't find a pending action with that confirmation token. "
                "Ask the user to request the action again."
            )

        self._confirmed_fingerprints.add(pending.fingerprint)
        self._audit_log(
            "confirmed",
            pending.tool_name,
            pending.arguments,
            token,
        )
        return (
            f"Confirmation recorded for '{pending.tool_name}'. "
            f"Now retry that same tool with the same arguments. "
            f"Summary: {pending.summary}"
        )

    def cancel(self, token: str) -> str:
        pending = self._pending.pop(token.strip(), None)
        if pending is None:
            return "No pending action matched that token."

        self._audit_log(
            "cancelled",
            pending.tool_name,
            pending.arguments,
            token,
        )
        return f"Cancelled pending action '{pending.tool_name}'."

    def list_pending(self) -> list[PendingAction]:
        return list(self._pending.values())

    @staticmethod
    def _summarize(tool_name: str, arguments: dict[str, Any]) -> str:
        if not arguments:
            return f"Run {tool_name}"
        parts = []
        for key, value in list(arguments.items())[:6]:
            text = str(value)
            if len(text) > 80:
                text = text[:77] + "..."
            parts.append(f"{key}={text}")
        return f"Run {tool_name} ({', '.join(parts)})"

    @staticmethod
    def _block_message(pending: PendingAction) -> str:
        return (
            "CONFIRMATION_REQUIRED. Do not claim the action succeeded. "
            f"Explain this pending action to the user in plain language: {pending.summary}. "
            "Ask if they want you to proceed. "
            f"If they clearly say yes, call jinx_confirm_pending_action with "
            f"confirmation_token='{pending.token}', then retry the original tool "
            "with the same arguments. "
            f"If they say no, call jinx_cancel_pending_action with "
            f"confirmation_token='{pending.token}'."
        )
