"""
SmartClean AI — CLI entry point (v1 scope: scan, cache, clean, report).

Run via: python -m smartclean.cli <command>
Or, after packaging: smartclean <command>
"""
from __future__ import annotations

import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.prompt import Confirm
from rich.table import Table

from smartclean import config
from smartclean.core import scanner, cache, report, stale_projects, health, quarantine
from smartclean.core.safety import safe_remove, build_removal_plan
from smartclean.utils.formatting import human_size, human_days

app = typer.Typer(help="SmartClean AI — safe, explainable Windows storage optimization.")
console = Console()


def _setup_logging() -> None:
    config.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(config.LOG_PATH),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.callback()
def main() -> None:
    _setup_logging()


def _execute_deletion(items: list[Path], *, soft: bool) -> tuple[int, int]:
    """Delete each top-level item either permanently or into quarantine. Returns (freed_bytes, count)."""
    freed = 0
    count = 0
    for item in items:
        if soft:
            entry = quarantine.soft_delete(item)
            if entry:
                freed += entry.size_bytes
                count += 1
        else:
            result = safe_remove(item, dry_run=False)
            if result.removed:
                freed += result.would_remove_bytes
                count += 1
    return freed, count


def _confirm_deletion(file_count: int, total_bytes: int, *, soft: bool, extra: str = "") -> bool:
    if soft:
        prompt = (
            f"Move these {file_count} file(s) ({human_size(total_bytes)}){extra} to quarantine? "
            f"Restorable for {config.QUARANTINE_RETENTION_DAYS} days via 'smartclean restore'"
        )
    else:
        prompt = f"Permanently delete these {file_count} file(s) ({human_size(total_bytes)}){extra}? This cannot be undone"
    return Confirm.ask(prompt)


@app.command()
def scan(
    drive: str = typer.Option("C:\\", help="Root path/drive to scan."),
    top: int = typer.Option(15, help="Number of largest files/folders to show."),
) -> None:
    """Scan a drive and show a storage dashboard."""
    root = Path(drive)
    if not root.exists():
        console.print(f"[red]Path not found:[/red] {root}")
        raise typer.Exit(code=1)

    with console.status(f"Scanning {root} ..."):
        result = scanner.scan(root, top_n_files=top, top_n_folders=top)

    report.render_scan_summary(result)


@app.command()
def cache_cmd(
    clean: bool = typer.Option(False, "--clean", help="Also clean caches after showing sizes."),
    soft: bool = typer.Option(False, "--soft", help="Quarantine instead of permanent delete (restorable for 30 days)."),
) -> None:
    """
    Detect known cache locations and optionally clean them.

    With --clean: builds the exact list of files that would be deleted,
    shows it (like `apt` listing packages before install), then asks a
    single y/n. Deletion is permanent by default; pass --soft to quarantine
    instead (restorable via `smartclean restore`).
    """
    with console.status("Scanning cache locations..."):
        findings = cache.find_caches()

    report.render_cache_findings(findings)

    if not clean:
        return

    to_clean = [f for f in findings if f.exists and f.size_bytes > 0]
    if not to_clean:
        console.print("[green]Nothing to clean.[/green]")
        return

    console.print()  # spacing before the file list
    all_files: list = []
    top_level_items: list = []
    total_bytes = 0
    for finding in to_clean:
        for base in finding.resolved_paths:
            if not base.exists():
                continue
            for child in base.iterdir():
                files, size = build_removal_plan(child)
                all_files.extend(files)
                total_bytes += size
                top_level_items.append(child)

    report.render_removal_preview(all_files, total_bytes)

    if not all_files:
        return

    if not _confirm_deletion(len(all_files), total_bytes, soft=soft):
        console.print("Cancelled. No files were deleted.")
        raise typer.Exit()

    freed, deleted_count = _execute_deletion(top_level_items, soft=soft)
    verb = "Quarantined" if soft else "Deleted"
    console.print(f"[bold green]{verb} {deleted_count} item(s), freed {human_size(freed)}.[/bold green]")


# Typer maps function name "cache_cmd" -> command "cache-cmd" by default; alias to "cache"
app.command(name="cache")(cache_cmd)


@app.command()
def clean(
    path: str = typer.Argument(..., help="File or folder to remove."),
    soft: bool = typer.Option(False, "--soft", help="Quarantine instead of permanent delete (restorable for 30 days)."),
) -> None:
    """
    Remove a single file or folder, subject to protected-path checks.

    Shows the exact list of files that will be deleted, then asks a single
    y/n. Deletion is permanent by default; pass --soft to quarantine instead.
    """
    target = Path(path)

    if not target.exists():
        console.print(f"[red]Path not found:[/red] {target}")
        raise typer.Exit(code=1)

    files, total_bytes = build_removal_plan(target)
    report.render_removal_preview(files, total_bytes)

    if not files:
        return

    if not _confirm_deletion(len(files), total_bytes, soft=soft):
        console.print("Cancelled. No files were deleted.")
        raise typer.Exit()

    if soft:
        entry = quarantine.soft_delete(target)
        if entry:
            console.print(f"[bold green]Quarantined[/bold green] {target} ({human_size(entry.size_bytes)})")
        else:
            console.print(f"[yellow]Not quarantined:[/yellow] {target} (protected path or missing)")
    else:
        result = safe_remove(target, dry_run=False)
        if result.removed:
            console.print(f"[bold green]Deleted[/bold green] {result.path} ({human_size(result.would_remove_bytes)} freed)")
        else:
            console.print(f"[yellow]Not fully deleted:[/yellow] {result.path} ({result.skipped_reason})")


@app.command()
def stale(
    root: list[str] = typer.Option(
        None, "--root", help="Directory to search for projects. Repeatable. Defaults to common dev folders."
    ),
    days: int = typer.Option(
        config.STALE_PROJECT_DAYS, help="Inactivity threshold in days before a project counts as stale."
    ),
    clean: bool = typer.Option(False, "--clean", help="Also delete the artifact folders after review."),
    soft: bool = typer.Option(False, "--soft", help="Quarantine instead of permanent delete (restorable for 30 days)."),
) -> None:
    """
    Find dev projects (node_modules, .venv, target, build, dist, .next,
    vendor, __pycache__) whose last activity -- git commit date if
    available, else file modified date -- is older than --days.

    This is the "smart" judgment call: same folder name (e.g. node_modules)
    is fine to leave in an active repo, but free space in an abandoned one.
    """
    roots = [Path(r) for r in root] if root else None
    resolved_roots = roots or [r for r in config.DEV_ROOT_CANDIDATES if r.exists()]

    if not resolved_roots:
        console.print(
            "[yellow]No default dev folders found (Documents/Projects/source/dev/code/workspace). "
            "Pass --root explicitly, e.g. --root C:\\Users\\you\\repos[/yellow]"
        )
        raise typer.Exit(code=1)

    with console.status(f"Searching {len(resolved_roots)} root(s) for stale projects..."):
        projects = stale_projects.find_stale_projects(resolved_roots, stale_days=days)

    report.render_stale_projects(projects)

    if not clean or not projects:
        return

    all_files: list = []
    total_bytes = 0
    artifact_items: list = []
    for project in projects:
        for artifact in project.artifact_dirs:
            files, size = build_removal_plan(artifact)
            all_files.extend(files)
            total_bytes += size
            artifact_items.append(artifact)

    console.print()
    report.render_removal_preview(all_files, total_bytes)
    if not all_files:
        return

    if not _confirm_deletion(len(all_files), total_bytes, soft=soft, extra=f" from {len(projects)} stale project(s)"):
        console.print("Cancelled. No files were deleted.")
        raise typer.Exit()

    freed, _count = _execute_deletion(artifact_items, soft=soft)
    verb = "Quarantined" if soft else "Freed"
    console.print(f"[bold green]{verb} {human_size(freed)} from stale projects.[/bold green]")


@app.command(name="health")
def health_cmd(
    drive: str = typer.Option("C:\\", help="Drive to score."),
    root: list[str] = typer.Option(None, "--root", help="Dev folder(s) to check for stale projects."),
) -> None:
    """Compute the Storage Health Score (0-100) from a scan + cache + stale-project check."""
    root_path = Path(drive)
    if not root_path.exists():
        console.print(f"[red]Path not found:[/red] {root_path}")
        raise typer.Exit(code=1)

    dev_roots = [Path(r) for r in root] if root else [r for r in config.DEV_ROOT_CANDIDATES if r.exists()]

    with console.status("Running full health check (scan + cache + stale projects)..."):
        scan_result = scanner.scan(root_path)
        cache_findings = cache.find_caches()
        stale_list = stale_projects.find_stale_projects(dev_roots) if dev_roots else []

    score = health.compute_health_score(scan_result, cache_findings, stale_list)
    report.render_health_score(score)


@app.command(name="quarantine")
def quarantine_cmd(
    purge: bool = typer.Option(False, "--purge", help=f"Permanently delete entries older than {config.QUARANTINE_RETENTION_DAYS} days."),
) -> None:
    """List everything currently in quarantine, or purge expired entries."""
    if purge:
        purged = quarantine.purge_expired()
        if not purged:
            console.print("[green]Nothing past retention to purge.[/green]")
            return
        freed = sum(e.size_bytes for e in purged)
        console.print(f"[bold green]Purged {len(purged)} expired item(s), freed {human_size(freed)}.[/bold green]")
        return

    entries = quarantine.list_entries()
    if not entries:
        console.print("[green]Quarantine is empty.[/green]")
        return

    table = Table(title=f"Quarantine ({len(entries)} item(s))")
    table.add_column("ID")
    table.add_column("Original Path")
    table.add_column("Size", justify="right")
    table.add_column("Quarantined")

    from smartclean.core.scanner import days_since
    total = 0
    for e in entries:
        table.add_row(e.id, e.original_path, human_size(e.size_bytes), f"{human_days(days_since(e.deleted_at))} ago")
        total += e.size_bytes

    console.print(table)
    console.print(
        f"[bold]{human_size(total)} total in quarantine.[/bold] "
        f"Restore with 'smartclean restore <ID>', or purge with 'smartclean quarantine --purge'."
    )


@app.command()
def restore(
    entry_id: str = typer.Argument(..., help="Quarantine entry ID (see 'smartclean quarantine')."),
) -> None:
    """Restore a quarantined file or folder to its original location."""
    ok, message = quarantine.restore(entry_id)
    if ok:
        console.print(f"[bold green]{message}[/bold green]")
    else:
        console.print(f"[red]Restore failed:[/red] {message}")
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
