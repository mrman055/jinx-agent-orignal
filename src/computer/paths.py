"""Path allowlist validation for permissioned computer access."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.computer import config as computer_config


@dataclass(frozen=True)
class PathCheck:
    path: Path | None
    error: str = ""

    @property
    def is_ok(self) -> bool:
        return self.path is not None and not self.error


def _is_sensitive_name(name: str) -> bool:
    lowered = name.lower()
    if lowered in computer_config.SENSITIVE_NAMES:
        return True
    return any(
        lowered.endswith(suffix) for suffix in computer_config.SENSITIVE_SUFFIXES
    )


def is_sensitive_path(path: Path) -> bool:
    return _is_sensitive_name(path.name)


def resolve_allowed_path(raw_path: str) -> PathCheck:
    """
    Resolve a user-supplied path and ensure it stays inside an allowlisted root.

    Blocks path traversal escapes and sensitive filenames.
    """

    if not computer_config.COMPUTER_ENABLED:
        return PathCheck(None, "Computer access is not enabled.")

    roots = computer_config.allowed_roots()
    if not roots:
        return PathCheck(
            None,
            "Computer access is enabled but no valid JINX_ALLOWED_PATHS are configured.",
        )

    text = str(raw_path or "").strip()
    if not text:
        return PathCheck(None, "I need a file or folder path.")

    try:
        candidate = Path(text).expanduser().resolve()
    except OSError as exc:
        return PathCheck(None, f"I couldn't resolve that path. Error: {exc}")

    if is_sensitive_path(candidate):
        return PathCheck(
            None,
            "That path looks sensitive and is blocked by Jinx safety rules.",
        )

    for root in roots:
        try:
            candidate.relative_to(root)
            return PathCheck(candidate)
        except ValueError:
            continue

    return PathCheck(
        None,
        "That path is outside the configured computer allowlist.",
    )
