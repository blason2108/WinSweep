"""
Storage scanner: disk usage overview, largest files/folders, and file-type
distribution for a given root path (typically a drive like C:\\).
"""
from __future__ import annotations

import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import psutil


@dataclass
class FileEntry:
    path: Path
    size: int
    modified: float  # epoch seconds
    accessed: float


@dataclass
class ScanResult:
    root: Path
    total_bytes: int
    used_bytes: int
    free_bytes: int
    largest_files: list[FileEntry] = field(default_factory=list)
    largest_folders: list[tuple[Path, int]] = field(default_factory=list)
    type_distribution: dict[str, int] = field(default_factory=dict)
    files_scanned: int = 0
    errors: int = 0
    atime_reliable: bool = True


def disk_usage(root: Path) -> tuple[int, int, int]:
    """Return (total, used, free) bytes for the drive containing `root`."""
    usage = psutil.disk_usage(str(root))
    return usage.total, usage.used, usage.free


def scan(
    root: Path,
    *,
    top_n_files: int = 15,
    top_n_folders: int = 15,
    skip_dirs: set[str] | None = None,
) -> ScanResult:
    """
    Walk `root` once, collecting:
      - top N largest files
      - top N largest immediate-child folders (by total size)
      - file-type distribution by extension
      - a heuristic check on whether last-access-time looks trustworthy
        (NTFS often has atime updates disabled system-wide, which would
        silently make "rarely accessed" recommendations wrong)
    """
    skip_dirs = skip_dirs or {"$Recycle.Bin", "System Volume Information", "Windows.old"}

    total, used, free = disk_usage(root)
    result = ScanResult(root=root, total_bytes=total, used_bytes=used, free_bytes=free)

    folder_sizes: dict[Path, int] = defaultdict(int)
    type_sizes: dict[str, int] = defaultdict(int)

    # Reservoir-free "top N" via a simple sorted insert since N is small.
    top_files: list[FileEntry] = []

    atime_equals_mtime_count = 0
    sampled = 0

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        dirpath_p = Path(dirpath)

        for fname in filenames:
            fpath = dirpath_p / fname
            try:
                st = fpath.stat()
            except OSError:
                result.errors += 1
                continue

            result.files_scanned += 1
            size = st.st_size

            # Track size at the top-level-under-root folder for "largest folders"
            try:
                top_level = fpath.relative_to(root).parts[0]
                folder_sizes[root / top_level] += size
            except (ValueError, IndexError):
                pass

            ext = fpath.suffix.lower() or "(no extension)"
            type_sizes[ext] += size

            entry = FileEntry(path=fpath, size=size, modified=st.st_mtime, accessed=st.st_atime)
            if len(top_files) < top_n_files:
                top_files.append(entry)
                top_files.sort(key=lambda e: e.size, reverse=True)
            elif size > top_files[-1].size:
                top_files[-1] = entry
                top_files.sort(key=lambda e: e.size, reverse=True)

            # Cheap atime-reliability heuristic: sample first ~2000 files,
            # check how often atime == mtime exactly (a strong signal that
            # access-time tracking is disabled and just mirrors mtime).
            if sampled < 2000:
                sampled += 1
                if abs(st.st_atime - st.st_mtime) < 1:
                    atime_equals_mtime_count += 1

    if sampled > 0 and (atime_equals_mtime_count / sampled) > 0.9:
        result.atime_reliable = False

    result.largest_files = top_files
    result.largest_folders = sorted(folder_sizes.items(), key=lambda kv: kv[1], reverse=True)[:top_n_folders]
    result.type_distribution = dict(sorted(type_sizes.items(), key=lambda kv: kv[1], reverse=True))

    return result


def days_since(epoch_seconds: float) -> int:
    return int((time.time() - epoch_seconds) / 86400)
