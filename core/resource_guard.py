"""Resource pressure guard (AF-10).

Reads memory pressure from the host (Tier 0, read-only) and aborts a campaign
before a sample starts when free memory is too low or swap is nearly full.
The contract lives in docs/SAFETY_CONTRACTS.md Threat 3 and the ANTIFAKE test
matrix row AF-10: abort with ``RESOURCE_PRESSURE_ABORT`` when available memory
is below 1.5 GiB or swap usage is above 80%.

The guard never writes anything and never executes anything: it parses
``/proc/meminfo`` (or an injected path for tests) and returns a verdict.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

# Contract thresholds (docs/SAFETY_CONTRACTS.md Threat 3 / AF-10).
MIN_AVAILABLE_BYTES = int(1.5 * 1024**3)  # 1.5 GiB
MAX_SWAP_USED_FRACTION = 0.80

_MEMINFO_PATH = Path("/proc/meminfo")


@dataclass(frozen=True)
class ResourcePressure:
    """Result of one memory-pressure observation."""

    status: str  # "OK" | "PRESSURE"
    reason: str
    mem_available_bytes: Optional[int]
    swap_total_bytes: Optional[int]
    swap_used_bytes: Optional[int]
    swap_used_fraction: Optional[float]
    source: str


def _parse_meminfo(text: str) -> Dict[str, int]:
    """Parses /proc/meminfo content into a {key: bytes} dict.

    Values in /proc/meminfo are documented as kB (KiB). Malformed lines are
    skipped; missing keys stay missing.
    """
    values: Dict[str, int] = {}
    for line in text.splitlines():
        key, sep, rest = line.partition(":")
        if not sep:
            continue
        rest = rest.strip()
        # Only plain "123 kB" values; multi-value lines (HugePages etc.) skip.
        parts = rest.split()
        if len(parts) != 2 or parts[1] != "kB":
            continue
        try:
            values[key] = int(parts[0]) * 1024
        except ValueError:
            continue
    return values


def observe_memory_pressure(meminfo_path: Optional[Path] = None) -> ResourcePressure:
    """Reads memory pressure once. Read-only; raises OSError on read failure."""
    path = Path(meminfo_path) if meminfo_path is not None else _MEMINFO_PATH
    text = path.read_text(encoding="utf-8", errors="strict")
    values = _parse_meminfo(text)

    mem_available = values.get("MemAvailable")
    swap_total = values.get("SwapTotal")
    swap_free = values.get("SwapFree")

    if mem_available is None:
        raise ValueError("meminfo is missing MemAvailable")
    if swap_total is None or swap_free is None:
        # No swap configured: swap pressure cannot exist.
        swap_total = swap_total or 0
        swap_free = swap_free if swap_free is not None else 0

    swap_used = max(0, swap_total - swap_free)
    swap_fraction = (swap_used / swap_total) if swap_total > 0 else 0.0

    if mem_available < MIN_AVAILABLE_BYTES:
        return ResourcePressure(
            status="PRESSURE",
            reason=(
                f"RESOURCE_PRESSURE_ABORT: available memory {mem_available} B "
                f"is below the {MIN_AVAILABLE_BYTES} B floor"
            ),
            mem_available_bytes=mem_available,
            swap_total_bytes=swap_total,
            swap_used_bytes=swap_used,
            swap_used_fraction=swap_fraction,
            source=str(path),
        )
    if swap_fraction > MAX_SWAP_USED_FRACTION:
        return ResourcePressure(
            status="PRESSURE",
            reason=(
                f"RESOURCE_PRESSURE_ABORT: swap usage {swap_fraction:.2f} "
                f"exceeds the {MAX_SWAP_USED_FRACTION:.2f} ceiling"
            ),
            mem_available_bytes=mem_available,
            swap_total_bytes=swap_total,
            swap_used_bytes=swap_used,
            swap_used_fraction=swap_fraction,
            source=str(path),
        )
    return ResourcePressure(
        status="OK",
        reason="Memory pressure within contract thresholds",
        mem_available_bytes=mem_available,
        swap_total_bytes=swap_total,
        swap_used_bytes=swap_used,
        swap_used_fraction=swap_fraction,
        source=str(path),
    )
