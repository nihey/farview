"""Tests for low-CPU system telemetry (CPU, RAM, swap, temperature, disk)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from farview.stats import (  # noqa: E402
    MachineStats,
    format_stats,
    parse_android_stats,
    stats_severity,
)


class StatsTest(unittest.TestCase):
    def test_formats_and_scores_severity(self) -> None:
        gb = 1024**3
        ok = MachineStats(
            cpu_pct=22.4,
            ram_used=8 * gb,
            ram_total=16 * gb,
            swap_used=1 * gb,
            swap_total=4 * gb,
            temp_c=52.3,
            disk_used=100 * gb,
            disk_total=250 * gb,
        )
        self.assertEqual(format_stats(ok), "CPU 22% · RAM 8.0/16G · SWP 1.0/4.0G · 52C · DSK 40%")
        self.assertEqual(stats_severity(ok), "ok")

        warm = MachineStats(cpu_pct=78.0, temp_c=72.0)
        self.assertEqual(stats_severity(warm), "warm")

        hot = MachineStats(cpu_pct=30.0, temp_c=91.0)
        self.assertEqual(stats_severity(hot), "hot")

        full_disk = MachineStats(disk_used=95 * gb, disk_total=100 * gb)
        self.assertEqual(stats_severity(full_disk), "hot")

    def test_parses_android_stats_with_cpu_delta(self) -> None:
        sample = "\n".join(
            [
                "cpu  100 0 100 800 0 0 0 0",
                "cpu  150 0 150 900 0 0 0 0",
                "MemTotal:        8388608 kB",
                "MemAvailable:    2097152 kB",
                "SwapTotal:       4194304 kB",
                "SwapFree:        3145728 kB",
                "/dev/block/sda1 100000000 63000000 37000000 63% /data",
                "  level: 81",
                "  temperature: 392",
            ]
        )
        stats, prev = parse_android_stats(sample)
        self.assertIsNotNone(prev)
        self.assertEqual(stats.cpu_pct, 50.0)
        self.assertAlmostEqual(stats.ram_pct or 0.0, 75.0, places=1)
        self.assertAlmostEqual(stats.swap_pct or 0.0, 25.0, places=1)
        self.assertEqual(stats.temp_c, 39.2)
        self.assertAlmostEqual(stats.disk_pct or 0.0, 63.0, places=1)
        self.assertEqual(stats.battery_pct, 81)
        self.assertIn("CPU 50%", format_stats(stats))
        self.assertIn("39C", format_stats(stats))
        self.assertIn("BAT 81%", format_stats(stats))


if __name__ == "__main__":
    unittest.main()
