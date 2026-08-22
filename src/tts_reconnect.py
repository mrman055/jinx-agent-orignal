"""Resume Deepgram TTS after a mid-utterance websocket drop (NET-0000).

LiveKit skips TTS retry once any audio has been sent, so a dropped Aura-2
socket would cut the sentence off. We estimate the unspoken tail from how
long audio already played, then synthesize that remainder on a fresh stream.

Docs: https://docs.livekit.io/agents/logic/fallback-strategies/
"""

from __future__ import annotations

# Conversational English is roughly 13 characters of text per second of audio.
_CHARS_PER_SECOND = 13.0


def is_tts_socket_drop(error: BaseException) -> bool:
    status = getattr(error, "status_code", None)
    body = str(getattr(error, "body", "") or "")
    message = str(error)
    blob = f"{message} {body}".lower()
    if status in {1006, 1011}:
        return True
    return "net-0000" in blob or "websocket connection closed unexpectedly" in blob


def remaining_speech(text: str, pushed_duration: float) -> str:
    """Return the unspoken tail of ``text`` after ``pushed_duration`` seconds."""

    value = str(text or "").strip()
    if not value:
        return ""
    if pushed_duration <= 0:
        return value
    skip = min(len(value), int(pushed_duration * _CHARS_PER_SECOND))
    if skip <= 0:
        return value
    if skip >= len(value):
        return ""
    tail = value[skip:]
    if value[skip] not in " \n\t" and " " in tail:
        tail = tail.split(" ", 1)[1]
    return tail.lstrip()


def leftover_after_drop(text: str, pushed_duration: float, error: BaseException) -> str:
    if not is_tts_socket_drop(error):
        return ""
    return remaining_speech(text, pushed_duration)
