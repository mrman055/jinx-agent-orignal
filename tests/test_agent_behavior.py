"""Optional LiveKit behavioral smoke test (requires cloud credentials)."""

from __future__ import annotations

import os

import pytest
from livekit.agents import AgentSession

from src.agent import DefaultAgent
from src.persona import JINX_INSTRUCTIONS

pytestmark = pytest.mark.skipif(
    not (
        os.getenv("LIVEKIT_URL")
        and os.getenv("LIVEKIT_API_KEY")
        and os.getenv("LIVEKIT_API_SECRET")
        and os.getenv("GOOGLE_API_KEY")
    ),
    reason="Requires LIVEKIT_* and GOOGLE_API_KEY for behavioral LLM tests",
)


@pytest.mark.asyncio
async def test_jinx_identifies_herself():
    # UNVERIFIED: Please check docs.livekit.io for current AgentSession test API
    from livekit.plugins import google

    llm = google.LLM(
        model="gemini-3.7-flash",
        thinking_config={"thinking_level": "low"},
    )

    async with AgentSession(llm=llm) as session:
        await session.start(
            DefaultAgent(instructions=JINX_INSTRUCTIONS, greet_on_enter=False)
        )

        result = await session.run(user_input="Who are you?")

        await (
            result.expect.next_event()
            .is_message(role="assistant")
            .judge(
                llm,
                intent=(
                    "Identifies as Jinx, a personal AI companion. "
                    "Does not call itself Zoey."
                ),
            )
        )
