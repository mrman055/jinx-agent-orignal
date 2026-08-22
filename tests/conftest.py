"""Shared test setup."""

from __future__ import annotations

import pytest

from src.semantic import set_embedder


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """
    Point every database at a temporary directory.

    Without this, a test that forgets to override a DB path writes into the
    developer's real memories.
    """

    monkeypatch.setenv("JINX_DATA_DIR", str(tmp_path / "data"))
    yield


@pytest.fixture(autouse=True)
def no_live_embeddings():
    """
    Keep the whole suite off the embedding API.

    Tests that exercise semantic search install their own deterministic
    embedder; everything else must not make a network call to save a memory.
    """

    set_embedder(None)
    yield
    set_embedder(None)
