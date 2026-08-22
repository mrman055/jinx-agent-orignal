"""Resume leftover speech after a Deepgram websocket drop."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from livekit.agents._exceptions import APIStatusError

from src.tts_reconnect import is_tts_socket_drop, leftover_after_drop, remaining_speech


def test_socket_drop_is_detected_from_net0000_and_code_1006():
    error = APIStatusError(
        "Deepgram websocket connection closed unexpectedly",
        status_code=1006,
        body="msg.data=1011 msg.extra='NET-0000'",
    )
    assert is_tts_socket_drop(error) is True
    assert is_tts_socket_drop(RuntimeError("gemini 503")) is False


def test_remaining_speech_skips_the_already_played_prefix():
    text = "This is a long spoken reply that should continue after the drop."
    leftover = remaining_speech(text, pushed_duration=2.0)
    assert leftover
    assert leftover != text
    assert leftover in text
    assert not leftover.startswith("This is a long")


def test_leftover_after_drop_is_empty_when_the_error_is_not_a_socket_drop():
    assert leftover_after_drop("hello there", 1.0, RuntimeError("nope")) == ""


def test_full_text_is_retried_when_no_audio_played_yet():
    error = APIStatusError(
        "Deepgram websocket connection closed unexpectedly",
        status_code=1006,
        body="NET-0000",
    )
    assert leftover_after_drop("Hello Vander.", 0.0, error) == "Hello Vander."


@pytest.mark.asyncio
async def test_tts_node_resynthesizes_leftover_after_socket_drop(monkeypatch):
    from livekit.agents import Agent

    from src.agents import CompanionAgent

    async def dropping_tts(agent, text, model_settings):
        async for _chunk in text:
            pass
        yield SimpleNamespace(duration=2.0)
        raise APIStatusError(
            "Deepgram websocket connection closed unexpectedly",
            status_code=1006,
            body="NET-0000",
        )

    monkeypatch.setattr(Agent.default, "tts_node", dropping_tts)

    class _Audio:
        async def __aiter__(self):
            yield SimpleNamespace(frame=SimpleNamespace(duration=0.4))

    class _Synth:
        def __init__(self) -> None:
            self.texts: list[str] = []

        def synthesize(self, leftover: str, conn_options=None):
            self.texts.append(leftover)
            return _Audio()

    synth = _Synth()
    agent = CompanionAgent(greet_on_enter=False)
    agent._get_activity_or_raise = lambda: SimpleNamespace(
        tts=synth,
        session=SimpleNamespace(conn_options=SimpleNamespace(tts_conn_options=None)),
    )

    async def words():
        yield "This is a long spoken reply that should continue after the drop."

    frames = [frame async for frame in agent.tts_node(words(), None)]
    assert frames
    assert synth.texts
    assert "This is a long spoken reply" not in synth.texts[0]
