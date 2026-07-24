"""Rich-based terminal rendering for scan results and cache findings."""
from __future__ import annotations

from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from pathlib import Path

from smartclean.core.scanner import ScanResult
from smartclean.core.cache import CacheFinding
from smartclean.core.stale_projects import StaleProject
from smartclean.core.health import HealthScore
from smartclean.utils.formatting import human_size, human_days

console = Console()


def render_removal_preview(files: list[Path], total_bytes: int, *, max_display: int = 30) -> None:
    """
    Show the exact list of files a deletion would remove, like `apt`
    listing packages before "Do you want to continue? [Y/n]". Caps the
    printed list at `max_display` entries (a cache clean can easily be
    thousands of files) but the total count/size always reflects everything.
    """
    if not files:
        console.print("[green]Nothing to delete.[/green]")
        return

    table = Table(title=f"The following {len(files)} file(s) will be PERMANENTLY deleted")
    table.add_column("File")
    table.add_column("Size", justify="right")

    for f in files[:max_display]:
        try:
            size = f.stat().st_size
        except OSError:
            size = 0
        table.add_row(str(f), human_size(size))

    console.print(table)

    if len(files) > max_display:
        console.print(f"[dim]... and {len(files) - max_display} more file(s) not shown.[/dim]")

    console.print(f"[bold]Total: {len(files)} file(s), {human_size(total_bytes)}[/bold]")


def render_scan_summary(result: ScanResult) -> None:
    used_pct = (result.used_bytes / result.total_bytes * 100) if result.total_bytes else 0
    header = (
        f"[bold]{result.root}[/bold]\n"
        f"{human_size(result.used_bytes)} / {human_size(result.total_bytes)} used "
        f"({used_pct:.1f}%)  ·  {human_size(result.free_bytes)} free"
    )
    console.print(Panel(header, title="SmartClean Storage Overview", expand=False))

    if not result.atime_reliable:
        console.print(
            "[yellow]Note:[/yellow] last-access-time tracking looks disabled on this "
            "drive — 'rarely used' recommendations will fall back to modified-date instead."
        )

    folder_table = Table(title="Largest Folders")
    folder_table.add_column("Folder")
    folder_table.add_column("Size", justify="right")
    for path, size in result.largest_folders:
        folder_table.add_row(str(path), human_size(size))
    console.print(folder_table)

    file_table = Table(title="Largest Files")
    file_table.add_column("File")
    file_table.add_column("Size", justify="right")
    for entry in result.largest_files:
        file_table.add_row(str(entry.path), human_size(entry.size))
    console.print(file_table)

    type_table = Table(title="File Type Distribution (top 10)")
    type_table.add_column("Extension")
    type_table.add_column("Size", justify="right")
    for ext, size in list(result.type_distribution.items())[:10]:
        type_table.add_row(ext, human_size(size))
    console.print(type_table)

    console.print(
        f"[dim]Scanned {result.files_scanned} files, {result.errors} unreadable/skipped.[/dim]"
    )


def render_cache_findings(findings: list[CacheFinding]) -> None:
    table = Table(title="Cache Locations")
    table.add_column("Cache")
    table.add_column("Size", justify="right")
    table.add_column("Admin required?")
    table.add_column("Found?")

    total = 0
    for f in findings:
        table.add_row(
            f.name,
            human_size(f.size_bytes) if f.exists else "-",
            "yes" if f.requires_admin else "no",
            "[green]yes[/green]" if f.exists else "[dim]no[/dim]",
        )
        total += f.size_bytes

    console.print(table)
    console.print(f"[bold]Total reclaimable from caches: {human_size(total)}[/bold]")


def render_stale_projects(projects: list[StaleProject]) -> None:
    if not projects:
        console.print("[green]No stale projects found.[/green]")
        return

    table = Table(title=f"Stale Projects ({len(projects)} found)")
    table.add_column("Project")
    table.add_column("Artifacts")
    table.add_column("Size", justify="right")
    table.add_column("Last Activity", justify="right")
    table.add_column("Source")

    total = 0
    for p in projects:
        artifact_names = ", ".join(sorted({a.name for a in p.artifact_dirs}))
        table.add_row(
            str(p.project_root),
            artifact_names,
            human_size(p.artifact_size_bytes),
            human_days(p.days_inactive),
            p.last_activity_source,
        )
        total += p.artifact_size_bytes

    console.print(table)
    console.print(
        f"[bold]{human_size(total)} reclaimable from stale project artifacts.[/bold] "
        f"[dim](last-activity is git commit date when available, else file modified date)[/dim]"
    )


def render_health_score(health: HealthScore) -> None:
    if health.score >= 80:
        color = "green"
    elif health.score >= 50:
        color = "yellow"
    else:
        color = "red"

    console.print(Panel(f"[bold {color}]{health.score}/100[/bold {color}]", title="Storage Health Score", expand=False))

    if not health.deductions:
        console.print("[green]No issues found.[/green]")
        return

    table = Table(title="Score Breakdown")
    table.add_column("Reason")
    table.add_column("Points", justify="right")
    for reason, pts in health.deductions:
        table.add_row(reason, f"-{pts}")
    console.print(table)
