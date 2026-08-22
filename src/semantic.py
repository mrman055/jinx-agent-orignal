"""Embeddings for meaning-based memory recall.

Keyword search only finds a memory when the user happens to use the same words
they used when it was saved. Embeddings let "what do I drink in the morning"
reach a memory about espresso.

Every entry point here degrades to ``None`` or an empty result rather than
raising: memory that works less well is acceptable, memory that breaks the
conversation is not.
"""

from __future__ import annotations

import logging
import os
import struct
from typing import Any, Protocol

logger = logging.getLogger("agent-Jinx_3932")

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"

# Full-size vectors are 3072 floats, which is 12 KB per memory in SQLite for
# accuracy nobody will notice here. 768 keeps recall quality at a quarter of
# the storage.
EMBEDDING_DIMENSIONS = 768

# Below this, a semantic "match" is usually noise rather than a real relation.
DEFAULT_SIMILARITY_THRESHOLD = 0.55

# When keyword search already returns at least this many hits, an embedding
# lookup rarely changes the answer and is not worth the call.
DEFAULT_MIN_KEYWORD_HITS = 3


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


_embedder: Embedder | None = None
_embedder_resolved = False


def encode_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def decode_vector(blob: bytes | None) -> list[float]:
    if not blob:
        return []
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0

    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right, strict=True):
        dot += a * b
        left_norm += a * a
        right_norm += b * b

    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0

    return dot / ((left_norm**0.5) * (right_norm**0.5))


class FakeEmbedder:
    """Deterministic embedder for tests, keyed on exact phrases."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vectors.get(text.strip().lower(), []) for text in texts]


class GoogleEmbedder:
    """Embeddings via the Gemini API using the existing GOOGLE_API_KEY."""

    def __init__(self, *, model: str, api_key: str) -> None:
        from google import genai

        self._model = model
        self._client = genai.Client(api_key=api_key)

    def embed(self, texts: list[str]) -> list[list[float]]:
        from google.genai import types

        response = self._client.models.embed_content(
            model=self._model,
            contents=texts,
            config=types.EmbedContentConfig(
                output_dimensionality=EMBEDDING_DIMENSIONS,
            ),
        )
        return [list(item.values or []) for item in (response.embeddings or [])]


def set_embedder(embedder: Embedder | None) -> None:
    """
    Install an embedder explicitly.

    Passing None disables semantic search outright; it does not mean
    "unresolved", so no provider client will be built afterwards.
    """

    global _embedder, _embedder_resolved
    _embedder = embedder
    _embedder_resolved = True


def reset_embedder() -> None:
    """Forget the current embedder so it is resolved from the environment."""

    global _embedder, _embedder_resolved
    _embedder = None
    _embedder_resolved = False


def get_embedder() -> Embedder | None:
    """Return the active embedder, building the default one on first use."""

    global _embedder, _embedder_resolved

    if _embedder_resolved:
        return _embedder

    _embedder_resolved = True

    if os.getenv("JINX_SEMANTIC_MEMORY", "true").strip().lower() in {
        "0",
        "false",
        "no",
    }:
        return None

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        logger.info("No GOOGLE_API_KEY; memory search will use keywords only")
        return None

    model = os.getenv("JINX_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip()
    try:
        _embedder = GoogleEmbedder(model=model, api_key=api_key)
    except Exception:
        logger.warning("Could not start the embedder; using keyword search only")
        _embedder = None

    return _embedder


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Embed several strings in one request.

    Returns a list the same length as the input, using empty vectors for
    anything that could not be embedded.
    """

    if not texts:
        return []

    embedder = get_embedder()
    if embedder is None:
        return [[] for _ in texts]

    try:
        vectors = embedder.embed(texts)
    except Exception:
        logger.warning("Embedding failed; continuing without it", exc_info=True)
        return [[] for _ in texts]

    vectors = [list(vector or []) for vector in vectors]
    vectors.extend([] for _ in range(len(texts) - len(vectors)))
    return vectors[: len(texts)]


def embed_text(text: str) -> list[float]:
    """Embed one string, returning an empty vector on any failure."""

    return embed_texts([text])[0]


def similarity_threshold() -> float:
    raw = os.getenv("JINX_SEMANTIC_THRESHOLD", "").strip()
    if not raw:
        return DEFAULT_SIMILARITY_THRESHOLD
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_SIMILARITY_THRESHOLD


def min_keyword_hits() -> int:
    """How many keyword hits make a semantic lookup unnecessary."""

    raw = os.getenv("JINX_SEMANTIC_MIN_KEYWORD_HITS", "").strip()
    if not raw:
        return DEFAULT_MIN_KEYWORD_HITS
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_MIN_KEYWORD_HITS


def rank_by_similarity(
    query_vector: list[float],
    candidates: list[tuple[Any, list[float]]],
    *,
    threshold: float | None = None,
) -> list[tuple[Any, float]]:
    """Score candidates against the query, best first, dropping weak matches."""

    if not query_vector:
        return []

    limit = similarity_threshold() if threshold is None else threshold

    scored = []
    for item, vector in candidates:
        score = cosine_similarity(query_vector, vector)
        if score >= limit:
            scored.append((item, score))

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored
