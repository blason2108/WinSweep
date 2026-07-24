# WinSweep (v1 scaffold)

Safe, explainable Windows storage optimization. Current scope: **scan → cache → clean → stale-project detection → health score**. Duplicates, large-file finder, downloads analyzer, compression, and quarantine/restore are intentionally deferred (see below) so this stays small enough to actually finish and trust.

## Setup (on Windows)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

```powershell
# Storage overview for C:\
python -m smartclean.cli scan --drive C:\

# Show known cache sizes (Windows Temp, browser caches, npm/pip/Gradle/Maven, VS Code)
python -m smartclean.cli cache

# List every file that would be deleted across all caches, then a single
# y/n prompt (like `apt install`) before permanently deleting
python -m smartclean.cli cache --clean

# Remove a single file/folder: lists every file inside it, then y/n
python -m smartclean.cli clean "C:\path\to\folder"

# Find abandoned dev projects (node_modules, .venv, target, build, dist,
# .next, vendor, __pycache__) inactive for 90+ days -- checks git commit
# date first, falls back to file modified date
python -m smartclean.cli stale
python -m smartclean.cli stale --root "C:\Users\you\repos" --days 60
python -m smartclean.cli stale --clean   # review list, then y/n, then delete

# Storage Health Score (0-100), combining disk usage, cache accumulation,
# and stale-project size into one explainable number
python -m smartclean.cli health
```

## Safety model

Every deletion goes through `core/safety.py`, which:

1. Refuses to touch anything in `config.PROTECTED_PATHS` (home dir, Documents,
   Desktop, Downloads, `C:\Windows`, `C:\Program Files`, etc.) — checked in
   both directions (won't delete a protected path, and won't delete a folder
   that *contains* one). Protected files are excluded from the preview list
   itself, so what you're shown is exactly what will be attempted.
2. `build_removal_plan()` walks the target first and returns every individual
   file plus total size — this is what gets printed before any prompt, so
   you always see the real list, not a folder-level guess.
3. Exactly one y/n confirmation per command, shown after the full file list
   (capped at 30 entries on screen; the count/total always reflects everything).
   Answering "n" deletes nothing.
4. Deletion is **permanent** — no Recycle Bin. There is no dry-run flag
   anymore, because the file-list preview *is* the dry-run: you see exactly
   what would be removed before you ever type "y".
5. Logs every deletion (and every skip/failure) to `~/.smartclean/logs/smartclean.log`.

## Known Windows-specific caveats this scaffold already accounts for

- **NTFS last-access-time is often disabled by default** (`NtfsDisableLastAccessUpdate`).
  `scanner.py` samples files during a scan and flags `atime_reliable=False`
  when access-time looks like it's just mirroring modified-time, so
  "rarely accessed" recommendations don't quietly become wrong.
- **Some cache paths need admin elevation** (e.g. Windows Temp, Windows
  Update cache). `CacheFinding.requires_admin` flags these; the CLI doesn't
  attempt to self-elevate yet — that's a v1.1 item (likely via a UAC
  re-launch prompt or `pywin32`'s `ShellExecuteEx` with `runas`).
- **Locked files** (in use by a running process) raise `PermissionError`,
  which `safe_remove` catches and reports as "skipped: permission denied"
  rather than crashing the whole run.
- **No Recycle Bin safety net anymore.** Because deletion is permanent, the
  file-list preview + single confirmation is the *only* safety net before
  `--force`-equivalent behavior. If you want an "undo" story later, that's
  what the v3 quarantine folder (30-day retention) is for — worth prioritizing
  earlier than originally planned given this change.

## Not yet implemented

- Duplicate detection (SHA-256)
- Large file finder with move/compress actions
- Downloads folder analyzer
- Compression mode
- Quarantine + restore (soft-delete undo — worth prioritizing next, see caveat above)
- LLM-generated recommendation phrasing

## Project layout

```
smartclean/
  cli.py              # Typer commands: scan, cache, clean, stale, health
  config.py           # protected paths, cache locations, stale-project settings, thresholds
  core/
    scanner.py         # disk usage, largest files/folders, type distribution
    cache.py            # cache detection + cleaning
    stale_projects.py    # abandoned node_modules/.venv/target/build/etc detection
    health.py             # 0-100 Storage Health Score from scan+cache+stale data
    safety.py               # the ONLY place deletions happen
    report.py                # Rich dashboard rendering
  utils/
    formatting.py             # human_size(), human_days()
```

## The "smart" feature: stale project detection

This is the direct equivalent of CleanMahMac's headline feature, generalized
beyond Node: it distinguishes an artifact folder (`node_modules`, `.venv`,
`target`, `build`, `dist`, `.next`, `vendor`, `__pycache__`) that belongs to
a project you're actively working on from one that belongs to a project you
abandoned. Same folder name, very different judgment call — that judgment
is what makes this "smart" rather than a flat cache sweep.

How it decides "abandoned":
1. If the project has a `.git` folder, use the last commit date (`git log -1 --format=%ct`).
2. Otherwise, fall back to the most recent file-modified time in the project root (excluding the artifact folder itself, since its mtime just reflects the last install/build, not human activity).
3. Flag as stale if that's older than `--days` (default 90).

A marker file is required for most artifact types (e.g. `node_modules` only
counts if `package.json` sits next to it) so a coincidentally-named folder
doesn't get misclassified.
