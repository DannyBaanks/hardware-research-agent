"""AF-10 resource guard tests: synthetic /proc/meminfo, no host writes."""

import tempfile
import unittest
from pathlib import Path

from core.resource_guard import (
    MAX_SWAP_USED_FRACTION,
    MIN_AVAILABLE_BYTES,
    ResourcePressure,
    observe_memory_pressure,
)


def _meminfo_file(tmp: str, fields: dict) -> Path:
    lines = [f"{key}: {value} kB" for key, value in fields.items()]
    path = Path(tmp) / "meminfo"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class ResourceGuardTests(unittest.TestCase):
    def test_healthy_memory_is_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _meminfo_file(
                tmp,
                {"MemAvailable": 8_000_000, "SwapTotal": 2_000_000, "SwapFree": 1_900_000},
            )
            pressure = observe_memory_pressure(path)
            self.assertEqual(pressure.status, "OK")
            self.assertIn("within contract thresholds", pressure.reason)
            self.assertEqual(pressure.mem_available_bytes, 8_000_000 * 1024)
            self.assertAlmostEqual(pressure.swap_used_fraction, 0.05)

    def test_low_memory_aborts(self):
        with tempfile.TemporaryDirectory() as tmp:
            below = MIN_AVAILABLE_BYTES // 1024 - 1  # one KiB under the floor
            path = _meminfo_file(
                tmp,
                {"MemAvailable": below, "SwapTotal": 0, "SwapFree": 0},
            )
            pressure = observe_memory_pressure(path)
            self.assertEqual(pressure.status, "PRESSURE")
            self.assertIn("RESOURCE_PRESSURE_ABORT", pressure.reason)
            self.assertIn("available memory", pressure.reason)

    def test_swap_exhaustion_aborts(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Swap 90% used, memory fine.
            swap_total = 4_000_000
            swap_free = int(swap_total * (1 - MAX_SWAP_USED_FRACTION - 0.10))
            path = _meminfo_file(
                tmp,
                {"MemAvailable": 8_000_000, "SwapTotal": swap_total, "SwapFree": swap_free},
            )
            pressure = observe_memory_pressure(path)
            self.assertEqual(pressure.status, "PRESSURE")
            self.assertIn("RESOURCE_PRESSURE_ABORT", pressure.reason)
            self.assertIn("swap", pressure.reason)

    def test_swap_at_exactly_threshold_is_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            swap_total = 1_000_000
            swap_free = swap_total - int(swap_total * MAX_SWAP_USED_FRACTION)
            path = _meminfo_file(
                tmp,
                {"MemAvailable": 8_000_000, "SwapTotal": swap_total, "SwapFree": swap_free},
            )
            pressure = observe_memory_pressure(path)
            self.assertEqual(pressure.status, "OK")

    def test_no_swap_configured_is_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _meminfo_file(tmp, {"MemAvailable": 8_000_000})
            pressure = observe_memory_pressure(path)
            self.assertEqual(pressure.status, "OK")
            self.assertEqual(pressure.swap_total_bytes, 0)
            self.assertEqual(pressure.swap_used_fraction, 0.0)

    def test_missing_memavailable_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _meminfo_file(tmp, {"SwapTotal": 100, "SwapFree": 0})
            with self.assertRaises(ValueError):
                observe_memory_pressure(path)

    def test_unreadable_file_raises_oserror(self):
        with self.assertRaises(OSError):
            observe_memory_pressure(Path("/nonexistent/meminfo/xyz"))

    def test_malformed_lines_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "meminfo"
            path.write_text(
                "MemAvailable: 8000000 kB\n"
                "HugePages_Total:      0\n"
                "Garbage line without colon\n"
                "VmallocTotal:   huge\n",
                encoding="utf-8",
            )
            pressure = observe_memory_pressure(path)
            self.assertEqual(pressure.status, "OK")
            self.assertEqual(pressure.mem_available_bytes, 8_000_000 * 1024)

    def test_result_is_frozen_dataclass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _meminfo_file(tmp, {"MemAvailable": 8_000_000})
            pressure = observe_memory_pressure(path)
            self.assertIsInstance(pressure, ResourcePressure)
            with self.assertRaises(Exception):
                pressure.status = "TAMPERED"


if __name__ == "__main__":
    unittest.main()
