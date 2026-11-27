import tempfile
import unittest
from pathlib import Path

from data.compaction import (SnapshotPolicy, apply_snapshot_plan,
                             build_snapshot_plan, snapshot_inventory)


class TestSnapshotCompaction(unittest.TestCase):
    def _make(self, root: Path, dates):
        folder = root / "snapshots" / "bar_daily"
        folder.mkdir(parents=True)
        for day in dates:
            (folder / f"{day}.parquet").write_bytes(b"x" * 10)
        return folder

    def test_plan_keeps_latest_files_and_recent_days(self):
        with tempfile.TemporaryDirectory(prefix="jian_compact_") as tmp:
            root = Path(tmp)
            self._make(root, ["2025-01-01", "2025-01-02", "2025-01-03",
                              "2026-11-26", "2026-11-27"])
            plan = build_snapshot_plan(
                SnapshotPolicy(keep_files=2, keep_days=30),
                now="2026-11-27", root=root / "snapshots" / "bar_daily")
            self.assertEqual([e.date for e in plan.keep],
                             ["2026-11-26", "2026-11-27"])
            self.assertEqual(len(plan.prune), 3)

    def test_apply_moves_to_backup_not_delete(self):
        with tempfile.TemporaryDirectory(prefix="jian_compact_") as tmp:
            root = Path(tmp)
            folder = self._make(root, ["2025-01-01", "2025-01-02",
                                       "2026-11-26", "2026-11-27"])
            plan = build_snapshot_plan(
                SnapshotPolicy(keep_files=2, keep_days=30),
                now="2026-11-27", root=folder)
            manifest = apply_snapshot_plan(
                plan, SnapshotPolicy(keep_files=2, keep_days=30),
                backup_root=root / "backups")
            self.assertEqual(len(manifest["moved"]), 2)
            self.assertEqual(len(manifest["failed"]), 0)
            self.assertFalse((folder / "2025-01-01.parquet").exists())
            self.assertTrue((folder / "2026-11-27.parquet").exists())
            backups = list((root / "backups").glob("*/snapshots/*.parquet"))
            self.assertEqual(len(backups), 2)
            self.assertEqual(len(list((root / "backups").glob("*/manifest.json"))), 1)

    def test_empty_inventory(self):
        with tempfile.TemporaryDirectory(prefix="jian_compact_") as tmp:
            self.assertEqual(snapshot_inventory(Path(tmp) / "none"), [])
            self.assertEqual(build_snapshot_plan(root=Path(tmp) / "none").prune, [])


if __name__ == "__main__":
    unittest.main()
