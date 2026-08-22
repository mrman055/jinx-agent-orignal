"""Permissioned local-computer access for Jinx (opt-in, allowlisted)."""

from __future__ import annotations

import os
from pathlib import Path


def _split_env_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    parts: list[str] = []
    for chunk in raw.replace(";", os.pathsep).split(os.pathsep):
        item = chunk.strip().strip('"').strip("'")
        if item:
            parts.append(item)
    return parts


COMPUTER_ENABLED = os.getenv("JINX_COMPUTER_ENABLED", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

ALLOWED_PATHS = _split_env_list(os.getenv("JINX_ALLOWED_PATHS"))
ALLOWED_APPS = [
    name.lower() for name in _split_env_list(os.getenv("JINX_ALLOWED_APPS"))
]

MAX_READ_BYTES = 100_000
try:
    MAX_READ_BYTES = max(
        1_000, int(os.getenv("JINX_COMPUTER_MAX_READ_BYTES", "100000"))
    )
except ValueError:
    MAX_READ_BYTES = 100_000

# Filenames / suffixes that must never be read or opened, even inside allowlist.
SENSITIVE_NAMES = frozenset(
    {
        ".env",
        ".env.local",
        ".env.production",
        "credentials.json",
        "secrets.json",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
    }
)

SENSITIVE_SUFFIXES = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".kdbx",
    }
)


def apply_runtime(
    *,
    enabled: bool,
    paths: list[str],
    apps: list[str],
    max_read_bytes: int | None = None,
) -> None:
    """Apply frontend/dashboard registration without rewriting .env.local."""

    global COMPUTER_ENABLED, ALLOWED_PATHS, ALLOWED_APPS, MAX_READ_BYTES

    COMPUTER_ENABLED = bool(enabled)
    ALLOWED_PATHS = [str(item).strip() for item in paths if str(item).strip()]
    ALLOWED_APPS = [str(name).strip().lower() for name in apps if str(name).strip()]
    if max_read_bytes is not None:
        MAX_READ_BYTES = max(1_000, int(max_read_bytes))


def reload_from_environ() -> None:
    """Refresh settings from environment (useful in tests)."""

    apply_runtime(
        enabled=os.getenv("JINX_COMPUTER_ENABLED", "false").strip().lower()
        in {"1", "true", "yes", "on"},
        paths=_split_env_list(os.getenv("JINX_ALLOWED_PATHS")),
        apps=_split_env_list(os.getenv("JINX_ALLOWED_APPS")),
        max_read_bytes=_parse_max_read_bytes(),
    )


def _parse_max_read_bytes() -> int:
    try:
        return max(1_000, int(os.getenv("JINX_COMPUTER_MAX_READ_BYTES", "100000")))
    except ValueError:
        return 100_000


def allowed_roots() -> list[Path]:
    """Resolved allowlisted root directories that currently exist."""

    roots: list[Path] = []
    for raw in ALLOWED_PATHS:
        try:
            path = Path(raw).expanduser().resolve()
        except OSError:
            continue
        if path.exists() and path.is_dir():
            roots.append(path)
    return roots
