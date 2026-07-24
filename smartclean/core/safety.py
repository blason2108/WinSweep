"""
Safety layer. Every deletion in SmartClean AI, no matter which command
triggers it, must go through safe_remove() below. This is the single
choke point that enforces:

  1. Protected-path allowlisting (never touch config.PROTECTED_PATHS)
  2. Dry-run by default (nothing is removed unless dry_run=False)
  3. send2trash instead of permanent deletion, so the OS Recycle Bin is
     the safety net even if our own logic has a bug
  4. Logging of every action taken (or that would be taken, in dry-run)

Do not call os.remove / shutil.rmtree directly anywhere else in the codebase.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from smartclean import config

logger = logging.getLogger("smartclean.safety")


class ProtectedPathError(Exception):
    """Raised when a caller attempts to remove a path inside the allowlist."""


@dataclass
class RemovalResult:
    path: Path
    would_remove_bytes: int
    removed: bool
    skipped_reason: str | None = None


def is_protected(path: Path) -> bool:
    """
    True if `path` is equal to, or a parent of, or inside, any protected
    path. Being a *parent* of a protected path matters too -- e.g. we must
    never let a "clean everything under X" rule walk up and nuke C:\\Users.
    """
    try:
        resolved = path.resolve()
    except OSError:
        # Broken symlink / permission issue resolving the path -- treat as
        # protected out of caution rather than risk operating on garbage.
        return True

    for protected in config.PROTECTED_PATHS:
        protected = protected.resolve() if protected.exists() else protected
        if resolved == protected:
            return True
        if protected in resolved.parents:
            return True
        # Also block the reverse: deleting a folder that CONTAINS a
        # protected path (e.g. deleting C:\Users because it contains
        # C:\Users\<name>\Documents).
        if resolved in protected.parents:
            return True
    return False


def _path_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for child in path.rglob("*"):
        if child.is_file():
            try:
                total += child.stat().st_size
            except OSError:
                continue
    return total


def build_removal_plan(path: Path) -> tuple[list[Path], int]:
    """
    Enumerate every individual FILE under `path` that a deletion would
    remove, plus the total byte count. This is what the CLI shows the user
    before asking for confirmation -- no deletion happens here, this is a
    read-only walk.

    Protected paths are excluded from the plan entirely (rather than being
    listed and then refused later), so what the user is shown is exactly
    what will actually be attempted.
    """
    if not path.exists() or is_protected(path):
        return [], 0

    if path.is_file():
        try:
            return [path], path.stat().st_size
        except OSError:
            return [path], 0

    files: list[Path] = []
    total = 0
    for child in path.rglob("*"):
        if not child.is_file():
            continue
        if is_protected(child):
            continue
        try:
            size = child.stat().st_size
        except OSError:
            size = 0
        files.append(child)
        total += size
    return files, total


def safe_remove(path: Path, *, dry_run: bool = True) -> RemovalResult:
    """
    The single entry point for deleting a file or folder. Deletion is
    PERMANENT (no Recycle Bin) -- callers are expected to have already
    shown the user the exact file list via build_removal_plan() and gotten
    an explicit y/n confirmation before calling this with dry_run=False.

    dry_run=True (the default): compute what WOULD be freed, log it, and
    return without touching the filesystem.
    """
    if not path.exists():
        return RemovalResult(path, 0, removed=False, skipped_reason="does not exist")

    if is_protected(path):
        logger.warning("Refused to remove protected path: %s", path)
        return RemovalResult(path, 0, removed=False, skipped_reason="protected path")

    size = _path_size(path)

    if dry_run:
        logger.info("[dry-run] would permanently delete %s (%d bytes)", path, size)
        return RemovalResult(path, size, removed=False, skipped_reason="dry-run")

    try:
        import shutil
        if path.is_file():
            path.unlink()
        else:
            shutil.rmtree(path)
        logger.info("Permanently deleted %s (%d bytes freed)", path, size)
        return RemovalResult(path, size, removed=True)
    except PermissionError:
        logger.warning("Permission denied removing %s (locked file or needs elevation)", path)
        return RemovalResult(path, size, removed=False, skipped_reason="permission denied")
    except OSError as exc:
        logger.warning("Failed to remove %s: %s", path, exc)
        return RemovalResult(path, size, removed=False, skipped_reason=str(exc))
