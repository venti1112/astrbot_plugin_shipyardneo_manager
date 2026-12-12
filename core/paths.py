"""Workspace path rules for Bay filesystem and shell calls.

Bay rejects absolute paths, ``..`` traversal, and null bytes with
``400 invalid_path``. Validate locally so the UI gets a precise message before
any request leaves the process.
"""

from __future__ import annotations

import posixpath
import re

from .errors import NeoError

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_TEXT_LIMIT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def normalize_workspace_path(raw: str | None, *, allow_root: bool = False) -> str:
    """Normalize a path to a workspace-relative POSIX path.

    Args:
        raw: User supplied path, relative to ``/workspace``.
        allow_root: When true, an empty path or ``.`` returns ``"."``.

    Returns:
        A normalized relative path without leading ``./`` or trailing ``/``.

    Raises:
        NeoError: ``invalid_path`` for absolute paths, traversal, or control chars.
    """
    value = (raw or "").strip()
    if not value:
        if allow_root:
            return "."
        raise NeoError("invalid_path", "Path is required", params={"path": ""})

    if "\x00" in value or _TEXT_LIMIT_RE.search(value):
        raise NeoError("invalid_path", "Path contains control characters")
    if value.startswith(("/", "\\", "~")):
        raise NeoError("invalid_path", "Absolute paths are not allowed", params={"path": value})
    if _DRIVE_RE.match(value):
        raise NeoError("invalid_path", "Absolute paths are not allowed", params={"path": value})

    unified = value.replace("\\", "/")
    segments = [segment for segment in unified.split("/") if segment not in {"", "."}]
    if any(segment == ".." for segment in segments):
        raise NeoError("invalid_path", "Path traversal is not allowed", params={"path": value})

    normalized = posixpath.join(*segments) if segments else "."
    if normalized == "." and not allow_root:
        raise NeoError("invalid_path", "Path is required", params={"path": value})
    return normalized


def join_workspace_path(directory: str, name: str) -> str:
    """Join a directory and a child name into a workspace-relative path."""
    base = normalize_workspace_path(directory, allow_root=True)
    child = name.strip().replace("\\", "/").strip("/")
    if not child or child == ".":
        raise NeoError("invalid_path", "Entry name is required")
    if "/" in child or child == "..":
        raise NeoError("invalid_path", "Entry name must be a single path segment")
    return child if base == "." else f"{base}/{child}"


def safe_filename(raw: str | None, *, fallback: str = "download.bin") -> str:
    """Return the basename of a client supplied filename."""
    value = (raw or "").replace("\\", "/").strip()
    name = posixpath.basename(value)
    if not name or name in {".", ".."} or "\x00" in name:
        return fallback
    return name
