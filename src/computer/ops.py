"""Safe local filesystem and app operations behind allowlists."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from src.computer import config as computer_config
from src.computer.paths import is_sensitive_path, resolve_allowed_path

logger = logging.getLogger("agent-Jinx_3932")


def _disabled_message() -> str:
    return (
        "Computer access is not enabled. Vander registers folders and apps "
        "in the Jinx dashboard (http://127.0.0.1:8788), then Jinx can use "
        "those allowlisted paths. Do not dictate keys or full-disk access "
        "over voice."
    )


def list_allowed_roots() -> str:
    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    roots = computer_config.allowed_roots()
    if not roots:
        return (
            "Computer access is enabled, but no valid allowlisted folders "
            "were found. Set JINX_ALLOWED_PATHS to existing directories."
        )

    lines = [f"- {root}" for root in roots]
    return "Allowlisted computer folders:\n" + "\n".join(lines)


def list_directory(raw_path: str, *, limit: int = 50) -> str:
    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    check = resolve_allowed_path(raw_path)
    if not check.is_ok or check.path is None:
        return check.error

    path = check.path
    if not path.exists():
        return f"I couldn't find '{path}'."
    if not path.is_dir():
        return f"'{path}' is not a folder."

    limit = max(1, min(int(limit), 200))
    entries: list[str] = []
    try:
        children = sorted(
            path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())
        )
    except OSError as exc:
        return f"I couldn't list that folder. Error: {exc}"

    for child in children:
        if is_sensitive_path(child):
            continue
        marker = "/" if child.is_dir() else ""
        entries.append(f"{child.name}{marker}")
        if len(entries) >= limit:
            break

    if not entries:
        return f"Folder '{path}' is empty (or only contains blocked items)."

    return f"Contents of {path}:\n" + "\n".join(f"- {item}" for item in entries)


def read_text_file(raw_path: str) -> str:
    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    check = resolve_allowed_path(raw_path)
    if not check.is_ok or check.path is None:
        return check.error

    path = check.path
    if not path.exists():
        return f"I couldn't find '{path}'."
    if not path.is_file():
        return f"'{path}' is not a file."

    try:
        size = path.stat().st_size
    except OSError as exc:
        return f"I couldn't read that file. Error: {exc}"

    if size > computer_config.MAX_READ_BYTES:
        return (
            f"That file is too large to read ({size} bytes). "
            f"Max allowed is {computer_config.MAX_READ_BYTES} bytes."
        )

    try:
        raw = path.read_bytes()
    except OSError as exc:
        return f"I couldn't read that file. Error: {exc}"

    if b"\x00" in raw[:4096]:
        return "That file looks binary. I only read plain text files."

    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return f"File '{path}' is empty."
    return f"Contents of {path}:\n{text}"


def open_path(raw_path: str) -> str:
    """Open an allowlisted file/folder with the OS default handler."""

    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    check = resolve_allowed_path(raw_path)
    if not check.is_ok or check.path is None:
        return check.error

    path = check.path
    if not path.exists():
        return f"I couldn't find '{path}'."

    try:
        error = _open_with_os(path)
    except OSError as exc:
        logger.exception("Failed to open local path")
        return f"I couldn't open that path. Error: {exc}"

    if error:
        return error
    return f"Opened '{path}'."


def open_allowed_app(app_name: str) -> str:
    """Launch an app only if it appears in JINX_ALLOWED_APPS."""

    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    name = str(app_name or "").strip()
    if not name:
        return "I need an application name from the allowlist."

    allowed = computer_config.ALLOWED_APPS
    if not allowed:
        return (
            "No applications are allowlisted. Set JINX_ALLOWED_APPS "
            "(for example: notepad;calc)."
        )

    key = name.lower()
    if key not in allowed and Path(name).name.lower() not in allowed:
        return (
            f"'{name}' is not in JINX_ALLOWED_APPS. "
            f"Allowed: {', '.join(sorted(allowed))}."
        )

    try:
        error = _launch_app(name)
    except OSError as exc:
        logger.exception("Failed to open allowed app")
        return f"I couldn't open '{name}'. Error: {exc}"

    if error:
        return error
    return f"Opened application '{name}'."


def copy_path(source: str, destination: str) -> str:
    """Copy a file or folder. Source and destination must both be allowlisted."""

    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    src_check = resolve_allowed_path(source)
    if not src_check.is_ok or src_check.path is None:
        return src_check.error
    dest_check = _resolve_destination(destination)
    if not dest_check.is_ok or dest_check.path is None:
        return dest_check.error

    src = src_check.path
    dest = dest_check.path
    if not src.exists():
        return f"I couldn't find '{src}'."

    try:
        dest = _copy_or_into(src, dest, move=False)
    except OSError as exc:
        logger.exception("Copy failed")
        return f"I couldn't copy that. Error: {exc}"
    return f"Done. Copied '{src}' to '{dest}'."


def move_path(source: str, destination: str) -> str:
    """Move a file or folder between allowlisted locations, including other drives."""

    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    src_check = resolve_allowed_path(source)
    if not src_check.is_ok or src_check.path is None:
        return src_check.error
    dest_check = _resolve_destination(destination)
    if not dest_check.is_ok or dest_check.path is None:
        return dest_check.error

    src = src_check.path
    dest = dest_check.path
    if not src.exists():
        return f"I couldn't find '{src}'."

    try:
        dest = _copy_or_into(src, dest, move=True)
    except OSError as exc:
        logger.exception("Move failed")
        return f"I couldn't move that. Error: {exc}"
    return f"Done. Moved '{src.name}' to '{dest}'."


def rename_path(source: str, new_name: str) -> str:
    """Rename a file or folder inside an allowlisted root."""

    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    src_check = resolve_allowed_path(source)
    if not src_check.is_ok or src_check.path is None:
        return src_check.error
    src = src_check.path
    if not src.exists():
        return f"I couldn't find '{src}'."

    name = str(new_name or "").strip()
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        return "Give a simple new name, without extra folders in it."

    dest = src.with_name(name)
    dest_check = resolve_allowed_path(str(dest))
    if not dest_check.is_ok or dest_check.path is None:
        return dest_check.error
    if dest.exists():
        return f"'{dest}' already exists."

    try:
        src.rename(dest)
    except OSError as exc:
        logger.exception("Rename failed")
        return f"I couldn't rename that. Error: {exc}"
    return f"Done. Renamed '{src.name}' to '{dest.name}'."


def delete_path(raw_path: str) -> str:
    """Delete an allowlisted file or folder. Sensitive names stay blocked."""

    if not computer_config.COMPUTER_ENABLED:
        return _disabled_message()

    check = resolve_allowed_path(raw_path)
    if not check.is_ok or check.path is None:
        return check.error

    path = check.path
    if not path.exists():
        return f"I couldn't find '{path}'."
    if path in computer_config.allowed_roots():
        return "I will not delete an allowlisted root folder."

    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as exc:
        logger.exception("Delete failed")
        return f"I couldn't delete that. Error: {exc}"
    return f"Done. Deleted '{path}'."


def _resolve_destination(raw_path: str):
    return resolve_allowed_path(raw_path)


def _copy_or_into(src: Path, dest: Path, *, move: bool) -> Path:
    if dest.exists() and dest.is_dir():
        dest = dest / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest_check = resolve_allowed_path(str(dest))
    if not dest_check.is_ok or dest_check.path is None:
        raise OSError(dest_check.error)
    dest = dest_check.path
    if move:
        shutil.move(str(src), str(dest))
        return dest
    if src.is_dir():
        shutil.copytree(src, dest, dirs_exist_ok=False)
    else:
        shutil.copy2(src, dest)
    return dest


def _open_with_os(path: Path) -> str | None:
    """Ask the OS to open a path. Return an error message, or None on success."""

    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
        return None

    command = (
        ["open", str(path)] if sys.platform == "darwin" else ["xdg-open", str(path)]
    )
    return _run_and_check(command, failure=f"I couldn't open '{path}'.")


def _launch_app(name: str) -> str | None:
    """Launch an allowlisted app. Return an error message, or None on success."""

    if sys.platform.startswith("win"):
        os.startfile(name)  # type: ignore[attr-defined]
        return None

    try:
        process = subprocess.Popen(
            [name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        return f"I couldn't open '{name}'. That application was not found."

    try:
        code = process.wait(timeout=0.4)
    except subprocess.TimeoutExpired:
        # Still running, so the OS accepted the launch.
        return None

    if code != 0:
        return (
            f"I couldn't open '{name}'. The process exited immediately (code {code})."
        )
    return None


def _run_and_check(command: list[str], *, failure: str) -> str | None:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except FileNotFoundError:
        return f"{failure} '{command[0]}' is not available on this machine."
    except subprocess.TimeoutExpired:
        return f"{failure} The request timed out."

    if completed.returncode == 0:
        return None

    detail = (completed.stderr or completed.stdout or "").strip()
    if detail:
        return f"{failure} {detail[:300]}"
    return f"{failure} The OS returned exit code {completed.returncode}."
