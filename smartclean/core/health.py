"""
Storage Health Score: a single 0-100 number derived from the same data the
other modules already collect (nothing new is scanned here). Deliberately
simple and transparent -- each deduction is named, so the score is
explainable rather than a black box.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from smartclean.core.cache import CacheFinding
from smartclean.core.scanner import ScanResult
from smartclean.core.stale_projects import StaleProject


@dataclass
class HealthScore:
    score: int
    deductions: list[tuple[str, int]] = field(default_factory=list)  # (reason, points)


def compute_health_score(
    scan: ScanResult,
    cache_findings: list[CacheFinding],
    stale_projects: list[StaleProject],
) -> HealthScore:
    score = 100
    deductions: list[tuple[str, int]] = []

    # 1. Disk usage pressure -- the closer to full, the worse.
    used_pct = (scan.used_bytes / scan.total_bytes * 100) if scan.total_bytes else 0
    if used_pct >= 95:
        pts = 25
    elif used_pct >= 90:
        pts = 15
    elif used_pct >= 80:
        pts = 8
    else:
        pts = 0
    if pts:
        deductions.append((f"Disk {used_pct:.0f}% full", pts))
        score -= pts

    # 2. Cache accumulation -- scaled against total disk size so it's fair
    #    across a 256GB laptop and a 4TB desktop.
    total_cache = sum(f.size_bytes for f in cache_findings)
    cache_pct = (total_cache / scan.total_bytes * 100) if scan.total_bytes else 0
    if cache_pct >= 5:
        pts = 15
    elif cache_pct >= 2:
        pts = 8
    elif cache_pct >= 0.5:
        pts = 3
    else:
        pts = 0
    if pts:
        deductions.append((f"Cache accumulation ({cache_pct:.1f}% of disk)", pts))
        score -= pts

    # 3. Stale dev projects -- size-scaled, capped so a handful of big
    #    abandoned projects doesn't dominate the whole score.
    stale_total = sum(p.artifact_size_bytes for p in stale_projects)
    stale_pct = (stale_total / scan.total_bytes * 100) if scan.total_bytes else 0
    pts = min(20, int(stale_pct * 4))
    if pts:
        deductions.append(
            (f"{len(stale_projects)} stale project(s) with unused build artifacts", pts)
        )
        score -= pts

    # 4. Unreliable access-time tracking isn't itself unhealthy, but it
    #    means other recommendations elsewhere in the tool are on shakier
    #    ground -- small, informational deduction only.
    if not scan.atime_reliable:
        deductions.append(("Access-time tracking looks disabled (recommendations less precise)", 2))
        score -= 2

    score = max(0, min(100, score))
    return HealthScore(score=score, deductions=deductions)
