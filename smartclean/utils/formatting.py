"""Small formatting helpers used across scanner/cache/report modules."""
from __future__ import annotations


def human_size(num_bytes: float) -> str:
    """Convert a byte count into a human-readable string, e.g. 4.2 GB."""
    step = 1024.0
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(num_bytes) < step:
            return f"{num_bytes:.1f} {unit}" if unit != "B" else f"{int(num_bytes)} {unit}"
        num_bytes /= step
    return f"{num_bytes:.1f} EB"


def human_days(days: int) -> str:
    """Convert a day count into a short human-readable string."""
    if days < 30:
        return f"{days}d"
    if days < 365:
        return f"{days // 30}mo"
    return f"{days // 365}y"
