"""Heuristics for transcripts that should not be treated as a real request.

Live STT drops fragments and one-word mishearings. Guessing a technical
topic from that ("Pagings." → memory paging, "Just" → a project) is worse
than asking again.
"""

from __future__ import annotations

import re

_OK_ONE_WORD = {
    "hey",
    "hi",
    "hello",
    "yo",
    "sup",
    "yeah",
    "yes",
    "yep",
    "no",
    "nope",
    "ok",
    "okay",
    "thanks",
    "jinx",
    "what",
    "why",
    "huh",
    "sure",
    "ready",
    "again",
    "play",
    "pause",
    "skip",
    "stop",
    "wait",
    "retry",
    "check",
    "go",
}

_FILLERS = {
    "just",
    "um",
    "uh",
    "ah",
    "er",
    "hmm",
    "hm",
    "mm",
    "mhm",
    "like",
    "so",
    "well",
    "anyway",
    "wait",
    "basically",
}

_TRAILING_INCOMPLETE = {
    "with",
    "that",
    "the",
    "a",
    "an",
    "to",
    "and",
    "or",
    "but",
    "if",
    "for",
    "of",
}

_GARBLED_PHRASES = (
    "on playing",
    "stroke on",
    "current stroke",
)

_CURRENT_ON = re.compile(r"\bthe current \w+ on \w+", re.IGNORECASE)

_INCOMPLETE_TAILS = (
    "can you",
    "could you",
    "would you",
    "i'm just",
    "i am just",
)

# These end in a preposition but are complete spoken questions.
_COMPLETE_ENDINGS = (
    "up to",
    "think of",
    "know of",
    "heard of",
    "sort of",
    "kind of",
    "instead of",
    "out of",
    "talk about",
    "care about",
    "going on",
)

# Live STT substitutions heard in real Jinx sessions.
_STT_REWRITES = (
    (re.compile(r"\bcopying\b", re.IGNORECASE), "chatting"),
    (
        re.compile(r"\ba system i\s+spotify\b", re.IGNORECASE),
        "access to my Spotify",
    ),
    (
        re.compile(r"\bsystem i\s+spotify\b", re.IGNORECASE),
        "access to my Spotify",
    ),
    (
        re.compile(r"\bcurrent order\b", re.IGNORECASE),
        "current hour",
    ),
    (
        re.compile(r"\bwhat are you on\??\b", re.IGNORECASE),
        "what are you up to",
    ),
    (
        re.compile(
            r"\b(?:kindly\s+)?(?:check|what's|whats|what).{0,80}\bplaying\b",
            re.IGNORECASE,
        ),
        "check what is currently playing",
    ),
)


def _words(text: str) -> list[str]:
    cleaned = str(text or "").strip().strip("\"'")
    return [
        part
        for part in cleaned.replace("?", " ")
        .replace("!", " ")
        .replace(",", " ")
        .split()
        if part
    ]


def looks_like_unclear_speech(text: str) -> bool:
    """True when the transcript looks cut off, filler-only, or garbled STT."""

    cleaned = str(text or "").strip().strip("\"'")
    if not cleaned:
        return True

    lowered = cleaned.lower()
    if any(fragment in lowered for fragment in _GARBLED_PHRASES):
        return True
    if _CURRENT_ON.search(cleaned):
        return True
    if any(lowered.rstrip(".,!?").endswith(tail) for tail in _INCOMPLETE_TAILS):
        return True

    words = _words(cleaned)
    if not words:
        return True

    tokens = [word.strip(".,;:").lower() for word in words]
    asked = "?" in cleaned
    normalized = lowered.rstrip(".,!?")
    complete_ending = any(normalized.endswith(ending) for ending in _COMPLETE_ENDINGS)

    last = tokens[-1]
    if (
        len(tokens) >= 3
        and last in _TRAILING_INCOMPLETE
        and not complete_ending
        and not (asked and len(tokens) >= 3)
    ):
        # "What are you up to?" is a finished question. "What I have to" is not.
        return True

    if all(token in _FILLERS for token in tokens):
        return True

    if len(tokens) == 1:
        return tokens[0] not in _OK_ONE_WORD

    # Two-word commands are real speech ("Try again", "Play it").
    # Only filler-only and cut-off tails are unclear, and those already returned.
    return False


def rewrite_likely_stt(text: str) -> str:
    """Fix STT substitutions that showed up in real calls."""

    rewritten = str(text or "")
    for pattern, replacement in _STT_REWRITES:
        rewritten = pattern.sub(replacement, rewritten)
    return rewritten
