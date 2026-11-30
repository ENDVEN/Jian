import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from config import settings
from data.market_db import DataLakeManager
from data.repair import (RepairCandidate, RepairPlan, RepairPolicy,
                         apply_plan, backup_file, build_repair_plan,
                         prune_backups, repair_one, restore_file,
                         rollback_session, validate_new)
from data.sync_service import ZONE_KLINE


def _frame(rows: int = 10, start: str = "2026-01-05", close: float = 10.0):
    dates = pd.bdate_range(start, periods=rows)
    return pd.DataFrame({
        "date": dates, "open": close, "high": close * 1.01,
        "low": close * 0.99, "close": close, "volume": 1000.0,
    })


class TestRepairPlan(unittest.TestCase):
    def test_plan_respects_batch_limit(self):
        report = {
            "zone": ZONE_KLINE,
            "bad_symbols": ["A", "B", "C"],
            "issues": {"A": ["空表"], "B": ["date 重复"], "C": ["close 有非正值"]},
        }
        plan = build_repair_plan(report, policy=RepairPolicy(max_batch=2))
        self.assertEqual(plan.total, 3)
        self.assertEqual([c.symbol for c in plan.candidates], ["A", "B"])
        self.assertEqual(plan.deferred, 1)

    def test_plan_uses_examples_when_bad_symbols_absent(self):
        report = {"zone": ZONE_KLINE,
                  "examples": [{"symbol": "A", "problems": ["空表"]}]}
        plan = build_repair_plan(report)
        self.assertEqual([c.symbol for c in plan.candidates], ["A"])

    def test_historical_ohlc_only_needs_review(self):
        report = {
            "zone": ZONE_KLINE, "bad_symbols": ["B0"],
            "issues": {"B0": ["low 高于 open/close"]},
            "details": {"B0": {"rows": 3000, "bad_rows": 2,
                               "last_date": "2026-11-27",
                               "last_bad_date": "2014-01-24"}},
        }
        plan = build_repair_plan(report)
        self.assertEqual(plan.review, 1)
        self.assertEqual(plan.candidates, [])

    def test_latest_ohlc_is_auto_candidate(self):
        report = {
            "zone": ZONE_KLINE, "bad_symbols": ["B0"],
            "issues": {"B0": ["low 高于 open/close"]},
            "details": {"B0": {"rows": 3000, "bad_rows": 1,
                               "last_date": "2026-11-27",
                               "last_bad_date": "2026-11-27"}},
        }
        plan = build_repair_plan(report)
        self.assertEqual([c.symbol for c in plan.candidates], ["B0"])

    def test_explicit_symbol_allows_review(self):
        report = {
            "zone": ZONE_KLINE, "bad_symbols": ["B0"],
            "issues": {"B0": ["low 高于 open/close"]},
            "details": {"B0": {"rows": 3000, "bad_rows": 2,
                               "last_date": "2026-11-27",
                               "last_bad_date": "2014-01-24"}},
        }
        plan = build_repair_plan(report, allow_review=True)
        self.assertEqual([c.symbol for c in plan.candidates], ["B0"])


class TestRepairGates(unittest.TestCase):
    def test_row_gate_rejects_short_replacement(self):
        allowed, reason = validate_new(_frame(300), _frame(200))
        self.assertFalse(allowed)
        self.assertIn("低于闸门", reason)

    def test_date_gate_rejects_short_coverage(self):
        old = _frame(10, "2026-01-05")
        new = _frame(10, "2026-02-02")
        allowed, reason = validate_new(old, new)
        self.assertFalse(allowed)
        self.assertIn("起始日", reason)

    def test_short_history_allows_small_drop_but_keeps_range(self):
        old = _frame(10)
        new = old.drop(index=[2, 3]).reset_index(drop=True)
        allowed, _reason = validate_new(old, new)
        self.assertTrue(allowed)

    def test_bad_old_file_can_be_replaced(self):
        old = _frame(10)
        old.loc[0, "close"] = -1
        allowed, reason = validate_new(old, _frame(10))
        self.assertTrue(allowed)
        self.assertIn("旧文件已有", reason)


class TestRepairApply(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._old_cat = os.environ.get("JIAN_CATALOG")
        os.environ["JIAN_CATALOG"] = "0"
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_repair_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = DataLakeManager()

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        if self._old_cat is None:
            os.environ.pop("JIAN_CATALOG", None)
        else:
            os.environ["JIAN_CATALOG"] = self._old_cat
        self._tmp.cleanup()

    def test_blocked_repair_keeps_old_file(self):
        old = _frame(300)
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", old))
        result = repair_one(self.lake, ZONE_KLINE, "600000",
                            lambda _s, _z: _frame(200),
                            backup_root=Path(self._tmp.name) / "backups")
        self.assertEqual(result.status, "blocked")
        self.assertEqual(len(self.lake.load_data(ZONE_KLINE, "600000")), 300)
        self.assertFalse((Path(self._tmp.name) / "backups").exists())

    def test_successful_repair_creates_backup_and_replaces(self):
        old = _frame(10, close=10.0)
        new = _frame(10, close=11.0)
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", old))
        root = Path(self._tmp.name) / "backups"
        result = repair_one(self.lake, ZONE_KLINE, "600000",
                            lambda _s, _z: new, backup_root=root)
        self.assertEqual(result.status, "ok")
        self.assertTrue(Path(result.backup).exists())
        self.assertEqual(len(self.lake.load_data(ZONE_KLINE, "600000")), 10)
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 11.0)
        self.assertAlmostEqual(
            float(pd.read_parquet(result.backup)["close"].iloc[0]), 10.0)

    def test_backup_restore(self):
        old = _frame(10, close=10.0)
        new = _frame(10, close=11.0)
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", old))
        session = Path(self._tmp.name) / "backups"
        backup = backup_file(self.lake, ZONE_KLINE, "600000", session)
        self.assertTrue(backup)
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", new))
        self.assertEqual(len(self.lake.load_data(ZONE_KLINE, "600000")), 10)
        self.assertTrue(restore_file(self.lake, ZONE_KLINE, "600000", backup))
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 10.0)

    def test_post_write_verify_failure_restores_old_file(self):
        old = _frame(10, close=10.0)
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", old))
        original_save = self.lake.save_data

        def _save_bad(zone, symbol, frame):
            bad = frame.copy()
            bad.loc[0, "close"] = -1
            return original_save(zone, symbol, bad)

        self.lake.save_data = _save_bad
        try:
            result = repair_one(self.lake, ZONE_KLINE, "600000",
                                lambda _s, _z: _frame(10, close=11.0),
                                backup_root=Path(self._tmp.name) / "backups")
        finally:
            self.lake.save_data = original_save
        self.assertEqual(result.status, "failed")
        self.assertIn("复检失败", result.reason)
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 10.0)

    def test_apply_plan_writes_manifest(self):
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", _frame(10)))
        report = {"zone": ZONE_KLINE, "bad_symbols": ["600000"],
                  "issues": {"600000": ["空表"]}}
        plan = build_repair_plan(report)
        root = Path(self._tmp.name) / "backups"
        results = apply_plan(self.lake, plan, lambda _s, _z: _frame(10, close=12.0),
                             backup_root=root)
        self.assertEqual(results[0].status, "ok")
        manifests = list(root.glob("*/manifest.json"))
        self.assertEqual(len(manifests), 1)

    def test_apply_plan_progress_and_cancel(self):
        for symbol in ("600000", "600001"):
            self.assertTrue(self.lake.save_data(ZONE_KLINE, symbol, _frame(10)))
        plan = RepairPlan(zone=ZONE_KLINE, candidates=[
            RepairCandidate("600000", ("空表",)),
            RepairCandidate("600001", ("空表",)),
        ], total=2)
        seen = []

        def _progress(done, total, symbol):
            seen.append((done, total, symbol))

        results = apply_plan(
            self.lake, plan, lambda _s, _z: _frame(10, close=12.0),
            backup_root=Path(self._tmp.name) / "backups",
            progress=_progress,
            should_stop=lambda: len(seen) >= 1)
        self.assertEqual(len(results), 1)
        self.assertEqual(seen[0], (0, 2, "600000"))
        manifests = list((Path(self._tmp.name) / "backups").glob("*/manifest.json"))
        self.assertEqual(len(manifests), 1)
        self.assertTrue('"cancelled": true' in manifests[0].read_text(encoding="utf-8"))

    def test_rollback_session_previews_then_restores(self):
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", _frame(10, close=10.0)))
        plan = RepairPlan(zone=ZONE_KLINE, total=1,
                          candidates=[RepairCandidate("600000", ("空表",))])
        session = Path(self._tmp.name) / "backups" / "rollback_me"
        apply_plan(self.lake, plan, lambda _s, _z: _frame(10, close=12.0),
                   session_dir=session)
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 12.0)

        preview = rollback_session(self.lake, session, apply=False)
        self.assertEqual(preview[0].status, "planned")
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 12.0)

        applied = rollback_session(self.lake, session, apply=True)
        self.assertEqual(applied[0].status, "ok")
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 10.0)
        self.assertTrue((session / "rollback.json").exists())

    def test_rollback_blocks_current_file_changed(self):
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", _frame(10, close=10.0)))
        plan = RepairPlan(zone=ZONE_KLINE, total=1,
                          candidates=[RepairCandidate("600000", ("空表",))])
        session = Path(self._tmp.name) / "backups" / "rollback_changed"
        apply_plan(self.lake, plan, lambda _s, _z: _frame(10, close=12.0),
                   session_dir=session)
        self.assertTrue(self.lake.save_data(ZONE_KLINE, "600000", _frame(5, close=13.0)))

        results = rollback_session(self.lake, session, apply=True)
        self.assertEqual(results[0].status, "blocked")
        self.assertIn("可能已被改动", results[0].reason)
        self.assertAlmostEqual(
            float(self.lake.load_data(ZONE_KLINE, "600000")["close"].iloc[0]), 13.0)

    def test_prune_keeps_current_session(self):
        root = Path(self._tmp.name) / "backups"
        for index in range(4):
            (root / f"old_{index}").mkdir(parents=True)
            (root / f"old_{index}" / "x.parquet").write_bytes(b"x")
        current = root / "current"
        current.mkdir(parents=True)
        prune_backups(root, RepairPolicy(retention_sessions=2, retention_days=99),
                      keep_session=current)
        self.assertTrue(current.exists())
        self.assertLessEqual(len([p for p in root.iterdir() if p.is_dir()]), 2)


if __name__ == "__main__":
    unittest.main()
