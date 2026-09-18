"""Drop mid-sentence Gemini stubs instead of speaking them."""

from __future__ import annotations

import pytest
from livekit.agents.llm import ChatChunk, ChoiceDelta

from src.llm_failover import ready_to_speak, stream_reply


def test_fragment_is_not_ready_to_speak():
    assert ready_to_speak("I'm doing really") is False
    assert ready_to_speak("Yeah, it's pretty cool to see the tech lining") is False


def test_complete_sentence_or_stream_end_is_ready():
    assert ready_to_speak("I'm doing really well.") is True
    assert ready_to_speak("Yep", stream_done=True) is True
    assert ready_to_speak("I'm doing really", stream_done=True) is True
    assert ready_to_speak("", stream_done=True) is False


def test_tool_call_flushes_immediately():
    assert ready_to_speak("", has_tool_call=True) is True


class _Stream:
    def __init__(self, chunks: list, error: Exception | None = None) -> None:
        self._chunks = chunks
        self._error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk
        if self._error is not None:
            raise self._error


class _LLM:
    def __init__(self, stream: _Stream) -> None:
        self._stream = stream

    def chat(self, **kwargs):
        return self._stream


@pytest.mark.asyncio
async def test_primary_stub_is_dropped_without_a_second_model():
    stub = ChatChunk(id="p", delta=ChoiceDelta(content="I'm doing really"))
    full = ChatChunk(
        id="f",
        delta=ChoiceDelta(content="I'm doing really well, thanks for asking."),
    )
    primary = _LLM(_Stream([stub], error=RuntimeError("503 UNAVAILABLE")))
    fallback = _LLM(_Stream([full]))

    spoken: list[str] = []
    with pytest.raises(RuntimeError, match="503"):
        async for chunk in stream_reply(primary, fallback, chat_kwargs={}):
            spoken.append(chunk.delta.content)
    assert spoken == []


@pytest.mark.asyncio
async def test_successful_stream_is_spoken_in_order():
    chunks = [
        ChatChunk(id="1", delta=ChoiceDelta(content="Hello. ")),
        ChatChunk(id="2", delta=ChoiceDelta(content="How are you?")),
    ]
    primary = _LLM(_Stream(chunks))

    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(primary, None, chat_kwargs={})
    ]
    assert spoken == ["Hello. ", "How are you?"]


@pytest.mark.asyncio
async def test_groq_failover_speaks_when_primary_dies_before_flush():
    stub = ChatChunk(id="p", delta=ChoiceDelta(content="I'm doing really"))
    full = ChatChunk(
        id="f",
        delta=ChoiceDelta(content="I'm doing really well, thanks for asking."),
    )
    primary = _LLM(_Stream([stub], error=RuntimeError("429 RESOURCE_EXHAUSTED")))
    groq = _LLM(_Stream([full]))

    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(
            primary,
            groq,
            chat_kwargs={"chat_ctx": None, "tools": []},
            allow_groq=True,
        )
    ]
    assert spoken == ["I'm doing really well, thanks for asking."]


@pytest.mark.asyncio
async def test_secondary_google_is_tried_before_groq():
    stub = ChatChunk(id="p", delta=ChoiceDelta(content="I'm doing really"))
    secondary_full = ChatChunk(id="s", delta=ChoiceDelta(content="Secondary reply."))
    groq_full = ChatChunk(id="g", delta=ChoiceDelta(content="Groq reply."))
    primary = _LLM(_Stream([stub], error=RuntimeError("429")))
    secondary = _LLM(_Stream([secondary_full]))
    groq = _LLM(_Stream([groq_full]))

    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(
            primary,
            groq,
            chat_kwargs={},
            allow_groq=True,
            secondaries=[secondary],
        )
    ]
    assert spoken == ["Secondary reply."]