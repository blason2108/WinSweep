"""
Quarantine (soft-delete). Opt-in via --soft on clean/cache/stale commands --
the default across the tool stays permanent delete, per an earlier explicit
decision, but this gives an undo window for anyone who wants one.

Design is deliberately simple: no sqlite, just a JSON index file next to a
flat quarantine folder. Each entry records where the item came from and
when it was quarantined, so restore() can put it back and purge_expired()
can clean up anything past the retention window.
"""
from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from smartclean import config
from smartclean.core.safety import is_protected


@dataclass
class QuarantineEntry:
    id: str
    original_path: str
    quarantined_path: str
    deleted_at: float
    size_bytes: int


def _load_index() -> list[dict]:
    if not config.QUARANTINE_INDEX.exists():
        return []
    try:
        return json.loads(config.QUARANTINE_INDEX.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        # A corrupt index shouldn't crash the tool -- treat as empty rather
        # than lose the ability to quarantine anything further. The
        # underlying files in QUARANTINE_DIR are untouched either way.
        return []


def _save_index(entries: list[dict]) -> None:
    config.QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    config.QUARANTINE_INDEX.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def _dir_size(path: Path) -> int:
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


def soft_delete(path: Path) -> QuarantineEntry | None:
    """
    Move `path` into the quarantine folder instead of deleting it, and
    record enough metadata to restore it later. Returns None (and does
    nothing) for protected or nonexistent paths, same as safe_remove.
    """
    if not path.exists() or is_protected(path):
        return None

    config.QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    size = _dir_size(path)

    entry_id = uuid.uuid4().hex[:12]
    dest = config.QUARANTINE_DIR / f"{entry_id}__{path.name}"

    shutil.move(str(path), str(dest))

    entry = QuarantineEntry(
        id=entry_id,
        original_path=str(path),
        quarantined_path=str(dest),
        deleted_at=time.time(),
        size_bytes=size,
    )

    entries = _load_index()
    entries.append(vars(entry))
    _save_index(entries)

    return entry


def list_entries() -> list[QuarantineEntry]:
    return [QuarantineEntry(**e) for e in _load_index()]


def restore(entry_id: str) -> tuple[bool, str]:
    """
    Move a quarantined item back to its original location. Fails safely
    (returns False + reason) rather than overwriting if something now
    occupies the original path, or clobbering an existing file/folder.
    """
    entries = _load_index()
    match = next((e for e in entries if e["id"] == entry_id), None)
    if match is None:
        return False, f"No quarantine entry with id '{entry_id}'"

    quarantined_path = Path(match["quarantined_path"])
    original_path = Path(match["original_path"])

    if not quarantined_path.exists():
        return False, "Quarantined file is missing on disk (index is stale)"

    if original_path.exists():
        return False, f"Restore target already exists: {original_path}"

    original_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(quarantined_path), str(original_path))

    entries = [e for e in entries if e["id"] != entry_id]
    _save_index(entries)
    return True, f"Restored to {original_path}"


def purge_expired(retention_days: int = config.QUARANTINE_RETENTION_DAYS) -> list[QuarantineEntry]:
    """
    Permanently delete quarantine entries older than `retention_days`.
    Returns the list of entries that were purged.
    """
    entries = _load_index()
    now = time.time()
    keep: list[dict] = []
    purged: list[QuarantineEntry] = []

    for e in entries:
        age_days = (now - e["deleted_at"]) / 86400
        if age_days >= retention_days:
            qpath = Path(e["quarantined_path"])
            try:
                if qpath.is_file():
                    qpath.unlink()
                elif qpath.exists():
                    shutil.rmtree(qpath)
            except OSError:
                # Leave the index entry in place if deletion failed, so a
                # future run retries rather than silently losing track of it.
                keep.append(e)
                continue
            purged.append(QuarantineEntry(**e))
        else:
            keep.append(e)

    _save_index(keep)
    return purged
