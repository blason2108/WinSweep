"""
Cache detection and cleaning. Reads the location list from config.py so
adding a new cache target is a config change, not a code change.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from smartclean import config
from smartclean.core.safety import RemovalResult, safe_remove


@dataclass
class CacheFinding:
    name: str
    resolved_paths: list[Path]
    size_bytes: int
    requires_admin: bool
    exists: bool


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for child in path.rglob("*"):
        if child.is_file():
            try:
                total += child.stat().st_size
            except OSError:
                continue
    return total


def _resolve_paths(entry: dict) -> list[Path]:
    """Handle entries with a glob_subpath (e.g. Firefox's randomized profile dir)."""
    base: Path = entry["path"]
    glob_subpath = entry.get("glob_subpath")
    if not glob_subpath:
        return [base] if base.exists() else []
    if not base.exists():
        return []
    return [p for p in base.glob(glob_subpath) if p.exists()]


def find_caches() -> list[CacheFinding]:
    """Scan all known cache locations and report their current size."""
    findings: list[CacheFinding] = []
    for entry in config.CACHE_LOCATIONS:
        resolved = _resolve_paths(entry)
        size = sum(_dir_size(p) for p in resolved)
        findings.append(
            CacheFinding(
                name=entry["name"],
                resolved_paths=resolved,
                size_bytes=size,
                requires_admin=entry["requires_admin"],
                exists=bool(resolved),
            )
        )
    return findings


def clean_cache(finding: CacheFinding, *, dry_run: bool = True) -> list[RemovalResult]:
    """
    Clean a single cache finding. Deletes CONTENTS of each resolved path
    (not the folder itself) so the owning application doesn't hit a
    missing-directory error on next launch.
    """
    results: list[RemovalResult] = []
    for base in finding.resolved_paths:
        if not base.exists():
            continue
        for child in base.iterdir():
            results.append(safe_remove(child, dry_run=dry_run))
    return results
