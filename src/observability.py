"""Session usage and latency collection.

LiveKit Cloud already stores traces in Agent insights. This module makes the
same numbers visible in Jinx's own logs, so a local run or a log drain can
answer "how slow was that turn" and "how many tokens did this call use"
without opening the dashboard.

Sources, from current LiveKit docs:

- ``session_usage_updated`` / ``session.usage`` for cumulative model usage
- ``ChatMessage.metrics`` (especially ``e2e_latency``) for per-turn latency

The deprecated session-level ``metrics_collected`` event is not used.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from src.storage.identity import current_user_id

logger = logging.getLogger("agent-Jinx_3932")
metrics_logger = logging.getLogger("jinx.metrics")


def _float_env(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


class SessionObserver:
    """Collects usage and latency without participating in the voice loop."""

    def __init__(self) -> None:
        self._llm_input_tokens = 0
        self._llm_output_tokens = 0
        self._turns = 0
        self._latencies: list[float] = []
        self._usage_models: list[dict[str, Any]] = []

    @classmethod
    def attach(cls, session: Any) -> SessionObserver:
        observer = cls()

        @session.on("session_usage_updated")
        def _on_usage(event: Any) -> None:
            observer.observe_usage(event)

        @session.on("conversation_item_added")
        def _on_item(event: Any) -> None:
            observer.observe_item(getattr(event, "item", event))

        return observer

    def observe_usage(self, event: Any) -> None:
        try:
            usage = getattr(event, "usage", None)
            models = list(getattr(usage, "model_usage", None) or [])
        except Exception:
            logger.debug("[Jinx Metrics] ignored unreadable usage event", exc_info=True)
            return

        input_tokens = 0
        output_tokens = 0
        dumped: list[dict[str, Any]] = []
        for model in models:
            payload = _model_payload(model)
            dumped.append(payload)
            if payload.get("type") == "llm_usage":
                input_tokens += int(payload.get("input_tokens") or 0)
                output_tokens += int(payload.get("output_tokens") or 0)

        self._llm_input_tokens = input_tokens
        self._llm_output_tokens = output_tokens
        self._usage_models = dumped
        _emit(
            {
                "event": "usage",
                "llm_input_tokens": input_tokens,
                "llm_output_tokens": output_tokens,
                "models": dumped,
            }
        )

    def observe_item(self, item: Any) -> None:
        try:
            role = str(getattr(item, "role", "") or "")
            if role != "assistant":
                return

            self._turns += 1
            metrics = getattr(item, "metrics", None) or {}
            latency = _maybe_float(
                metrics.get("e2e_latency") if isinstance(metrics, dict) else None
            )
            if latency is not None:
                self._latencies.append(latency)

            _emit(
                {
                    "event": "turn",
                    "e2e_latency": latency,
                    "turns": self._turns,
                }
            )
        except Exception:
            logger.debug("[Jinx Metrics] ignored unreadable turn event", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        latencies = list(self._latencies)
        avg = sum(latencies) / len(latencies) if latencies else None
        return {
            "turns": self._turns,
            "llm_input_tokens": self._llm_input_tokens,
            "llm_output_tokens": self._llm_output_tokens,
            "e2e_latency_count": len(latencies),
            "e2e_latency_avg": avg,
            "e2e_latency_max": max(latencies) if latencies else None,
            "estimated_cost_usd": _estimate_cost(
                self._llm_input_tokens,
                self._llm_output_tokens,
            ),
            "models": list(self._usage_models),
        }

    def log_summary(self) -> dict[str, Any]:
        snapshot = self.snapshot()
        _emit({"event": "session_summary", **snapshot})
        return snapshot


def _model_payload(model: Any) -> dict[str, Any]:
    dumper = getattr(model, "model_dump", None)
    if callable(dumper):
        payload = dumper()
        if isinstance(payload, dict):
            return payload
    return {
        "type": getattr(model, "type", None),
        "provider": getattr(model, "provider", None),
        "model": getattr(model, "model", None),
        "input_tokens": getattr(model, "input_tokens", 0),
        "output_tokens": getattr(model, "output_tokens", 0),
    }


def _maybe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _estimate_cost(input_tokens: int, output_tokens: int) -> float | None:
    input_rate = _float_env("JINX_COST_LLM_INPUT_PER_MILLION")
    output_rate = _float_env("JINX_COST_LLM_OUTPUT_PER_MILLION")
    if input_rate is None and output_rate is None:
        return None
    input_rate = input_rate or 0.0
    output_rate = output_rate or 0.0
    return (input_tokens / 1_000_000) * input_rate + (
        output_tokens / 1_000_000
    ) * output_rate


def _emit(payload: dict[str, Any]) -> None:
    payload.setdefault("user_id", current_user_id())
    metrics_logger.info(json.dumps(payload, default=str))
