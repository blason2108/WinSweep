"""
Central configuration for SmartClean AI.

Keeping every path list here (instead of scattered across modules) makes it
trivial to audit exactly what the tool is and isn't allowed to touch.
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Protected paths — NEVER deleted, NEVER recursed into for deletion, even if
# a cache/cleanup rule below would otherwise match something inside them.
# This is checked by core.safety.is_protected() before any removal.
# ---------------------------------------------------------------------------
USER_PROFILE = Path(os.environ.get("USERPROFILE", str(Path.home())))
WINDIR = Path(os.environ.get("WINDIR", r"C:\Windows"))

PROTECTED_PATHS: list[Path] = [
    USER_PROFILE,                      # never wholesale-delete the user's home
    USER_PROFILE / "Documents",
    USER_PROFILE / "Desktop",
    USER_PROFILE / "Pictures",
    USER_PROFILE / "Downloads",        # cleaned via review, never bulk-removed
    WINDIR,
    WINDIR / "System32",
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
]

# ---------------------------------------------------------------------------
# Known cache locations. Each entry is a dict describing:
#   name        - display name
#   path        - Path (may not exist on a given machine, that's fine)
#   requires_admin - whether deletion typically needs elevation
#   safe_to_delete_contents - if True, we delete CONTENTS of the folder,
#                             never the folder itself (keeps app from
#                             erroring out on next launch)
# ---------------------------------------------------------------------------
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", str(USER_PROFILE / "AppData" / "Local")))
APPDATA = Path(os.environ.get("APPDATA", str(USER_PROFILE / "AppData" / "Roaming")))
TEMP = Path(os.environ.get("TEMP", str(LOCALAPPDATA / "Temp")))

CACHE_LOCATIONS: list[dict] = [
    {
        "name": "Windows Temp",
        "path": WINDIR / "Temp",
        "requires_admin": True,
        "safe_to_delete_contents": True,
    },
    {
        "name": "User Temp",
        "path": TEMP,
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "Chrome Cache",
        "path": LOCALAPPDATA / "Google" / "Chrome" / "User Data" / "Default" / "Cache",
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "Edge Cache",
        "path": LOCALAPPDATA / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache",
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "Firefox Cache",
        # actual profile folder name is randomized; resolved at scan time
        "path": LOCALAPPDATA / "Mozilla" / "Firefox" / "Profiles",
        "requires_admin": False,
        "safe_to_delete_contents": True,
        "glob_subpath": "*/cache2",
    },
    {
        "name": "VS Code Cache",
        "path": APPDATA / "Code" / "Cache",
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "npm Cache",
        "path": APPDATA / "npm-cache",
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "pip Cache",
        "path": LOCALAPPDATA / "pip" / "Cache",
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "Gradle Cache",
        "path": USER_PROFILE / ".gradle" / "caches",
        "requires_admin": False,
        "safe_to_delete_contents": True,
    },
    {
        "name": "Maven Cache",
        "path": USER_PROFILE / ".m2" / "repository",
        "requires_admin": False,
        "safe_to_delete_contents": False,  # deleting a shared repo isn't a "cache clear", it's data loss risk
    },
]

# Large file thresholds (bytes)
LARGE_FILE_THRESHOLDS_MB = [500, 1024, 2048, 5120, 10240]

# "Rarely used" cutoff for analyzer recommendations, in days.
# NOTE: NTFS last-access-time tracking is disabled by default on most Windows
# installs (NtfsDisableLastAccessUpdate=1), so scanner.py falls back to
# modified-time when access-time looks unreliable (e.g. equals creation time
# for a large fraction of sampled files). Don't trust atime blindly.
RARELY_USED_DAYS = 180
ARCHIVE_CANDIDATE_DAYS = 365

DB_PATH = USER_PROFILE / ".smartclean" / "history.db"
LOG_PATH = USER_PROFILE / ".smartclean" / "logs" / "smartclean.log"

# ---------------------------------------------------------------------------
# Stale project detection (the "smart" feature -- inspired by CleanMahMac's
# abandoned node_modules detection, generalized to more ecosystems).
# ---------------------------------------------------------------------------

# Folder names that mark a build/dependency artifact worth reclaiming.
# Each maps to the "project marker" file(s) that identify the real project
# root one level up, so we don't misfire on a stray folder named "build".
ARTIFACT_DIRS: dict[str, list[str]] = {
    "node_modules": ["package.json"],
    ".venv": ["pyproject.toml", "requirements.txt", "setup.py"],
    "venv": ["pyproject.toml", "requirements.txt", "setup.py"],
    "__pycache__": [],  # ubiquitous, no marker required
    "target": ["Cargo.toml", "pom.xml"],  # Rust or Maven/Java
    "build": ["build.gradle", "build.gradle.kts", "setup.py", "CMakeLists.txt"],
    "dist": ["package.json"],
    ".next": ["package.json"],
    "vendor": ["go.mod"],
}

# Default roots to search for projects. Kept small on purpose -- scanning
# all of C:\ for node_modules is slow and mostly hits irrelevant folders.
# Users can override via `smartclean stale --root <path>`.
DEV_ROOT_CANDIDATES: list[Path] = [
    USER_PROFILE / "Documents",
    USER_PROFILE / "Projects",
    USER_PROFILE / "source",  # common VS default clone location
    USER_PROFILE / "dev",
    USER_PROFILE / "code",
    USER_PROFILE / "workspace",
]

# A project is "stale" if its most recent activity (git commit, or file
# mtime fallback) is older than this many days.
STALE_PROJECT_DAYS = 90

# ---------------------------------------------------------------------------
# Quarantine (soft-delete). Opt-in via --soft on clean/cache/stale commands.
# Default behavior stays permanent delete; quarantine is the safety net for
# anyone who wants an undo window instead.
# ---------------------------------------------------------------------------
QUARANTINE_DIR = USER_PROFILE / ".smartclean" / "quarantine"
QUARANTINE_INDEX = QUARANTINE_DIR / "index.json"
QUARANTINE_RETENTION_DAYS = 30
