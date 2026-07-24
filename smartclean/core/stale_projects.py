"""
Stale project detection -- the "smart" part of SmartClean AI.

Directly inspired by CleanMahMac's headline feature (finding abandoned
node_modules folders), generalized to more ecosystems: Python venvs,
Rust/Java build output, Next.js .next, Go vendor, __pycache__, etc.

The key judgment call this module makes, that a flat cache-size scan
can't: distinguishing an artifact folder that belongs to a project you're
actively working on from one that belongs to a project you abandoned
months ago. Deleting node_modules in an active repo is a minor
inconvenience (one `npm install` away); deleting it in a dead repo is
free disk space. Same folder name, very different judgment -- that
judgment is the point of this module.
"""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from smartclean import config


@dataclass
class StaleProject:
    project_root: Path
    artifact_dirs: list[Path] = field(default_factory=list)
    artifact_size_bytes: int = 0
    last_activity_epoch: float = 0.0
    last_activity_source: str = "mtime"  # "git" or "mtime"
    days_inactive: int = 0


def _dir_size(path: Path) -> int:
    total = 0
    for child in path.rglob("*"):
        if child.is_file():
            try:
                total += child.stat().st_size
            except OSError:
                continue
    return total


def _git_last_commit_epoch(project_root: Path) -> float | None:
    """
    Return the epoch timestamp of the last commit, or None if this isn't a
    git repo / git isn't available / the call fails for any reason. We
    never let a git failure crash the scan -- mtime fallback always works.
    """
    if not (project_root / ".git").exists():
        return None
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%ct"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def _mtime_last_activity(project_root: Path, exclude: set[Path]) -> float:
    """
    Fallback when there's no git history to check: most recent mtime among
    source files in the project root, excluding the artifact folders
    themselves (their mtime just reflects when the build/install last ran,
    not when the human last worked on the project).
    """
    latest = 0.0
    try:
        for child in project_root.iterdir():
            if child in exclude or child.name.startswith("."):
                continue
            try:
                if child.is_file():
                    latest = max(latest, child.stat().st_mtime)
                elif child.is_dir():
                    # one level of recursion into source subfolders is
                    # enough signal without re-walking huge trees
                    for grandchild in child.glob("*"):
                        if grandchild.is_file():
                            try:
                                latest = max(latest, grandchild.stat().st_mtime)
                            except OSError:
                                continue
            except OSError:
                continue
    except OSError:
        pass
    return latest


def find_stale_projects(
    roots: list[Path] | None = None,
    *,
    stale_days: int = config.STALE_PROJECT_DAYS,
) -> list[StaleProject]:
    """
    Search `roots` for project artifact folders (node_modules, .venv,
    target, build, dist, .next, vendor, __pycache__), determine each
    owning project's last activity date (git commit if available,
    otherwise file mtime), and return the ones inactive for more than
    `stale_days`.

    Results are grouped by PROJECT (not by artifact folder) since a
    project can have multiple artifact dirs (e.g. node_modules + dist)
    that should be judged and reported together.
    """
    roots = roots or [r for r in config.DEV_ROOT_CANDIDATES if r.exists()]
    findings: dict[Path, StaleProject] = {}

    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, _filenames in _walk_capped(root):
            for artifact_name in list(dirnames):
                if artifact_name not in config.ARTIFACT_DIRS:
                    continue

                artifact_path = dirpath / artifact_name
                project_root = dirpath
                markers = config.ARTIFACT_DIRS[artifact_name]

                # If markers are specified, require at least one to be
                # present so we don't misfire on a coincidentally-named
                # folder (e.g. a random folder called "build" with no
                # build.gradle/setup.py/CMakeLists.txt next to it).
                if markers and not any((project_root / m).exists() for m in markers):
                    continue

                # Don't descend into the artifact dir itself -- it can be
                # huge and none of it is relevant to further project
                # discovery.
                dirnames.remove(artifact_name)

                entry = findings.setdefault(project_root, StaleProject(project_root=project_root))
                entry.artifact_dirs.append(artifact_path)
                entry.artifact_size_bytes += _dir_size(artifact_path)

    # Resolve last-activity for each discovered project, once.
    now = time.time()
    result: list[StaleProject] = []
    for project in findings.values():
        git_epoch = _git_last_commit_epoch(project.project_root)
        if git_epoch is not None:
            project.last_activity_epoch = git_epoch
            project.last_activity_source = "git"
        else:
            project.last_activity_epoch = _mtime_last_activity(
                project.project_root, exclude=set(project.artifact_dirs)
            )
            project.last_activity_source = "mtime"

        if project.last_activity_epoch <= 0:
            continue  # couldn't determine activity, skip rather than guess

        project.days_inactive = int((now - project.last_activity_epoch) / 86400)
        if project.days_inactive >= stale_days:
            result.append(project)

    result.sort(key=lambda p: p.artifact_size_bytes, reverse=True)
    return result


def _walk_capped(root: Path, max_depth: int = 6):
    """
    os.walk-equivalent that stops descending past max_depth relative to
    root, so a broad root like Documents doesn't turn into a full-disk
    crawl. Skips node_modules/.venv/etc automatically once found (handled
    by the caller via dirnames.remove), and skips other noisy dirs.
    """
    import os

    skip = {".git", "$Recycle.Bin", "System Volume Information"}
    root_depth = len(root.parts)

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if d not in skip]
        depth = len(Path(dirpath).parts) - root_depth
        if depth >= max_depth:
            dirnames[:] = []
        yield Path(dirpath), dirnames, filenames
