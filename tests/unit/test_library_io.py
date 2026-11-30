import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data.formula_store import FormulaStore
from data.library_io import (apply_import, backup_library, build_current_bundle,
                             collect_library)
from data.library_transfer import build_bundle, parse_bundle, plan_import
from data.scan_strategy_store import ScanStrategyStore
from data.strategy_store import StrategyStore


def _fn(fid, name, text):
    return {"id": fid, "name": name,
            "segments": [{"text": text, "target": "main"}],
            "params_text": "", "source": "hub",
            "created_at": "2026-11-01 10:00:00",
            "updated_at": "2026-11-01 10:00:00"}


def _bt(fid="b1", name="策略", asset_id=""):
    return {"kind": "backtest", "id": fid, "name": name,
            "payload": {"asset_id": asset_id,
                        "segments": ["X := C > 1"], "function": "X := C > 1",
                        "params_text": "", "condition_buy": {},
                        "condition_sell": {}, "risk": {}, "index": {}, "fill": {},
                        "start_date": "", "end_date": "", "symbol": "", "note": ""}}


def _scan(fid="s1", name="筛选", asset_id=""):
    return {"kind": "scan", "id": fid, "name": name,
            "payload": {"config": {"scope": 0, "index_code": "",
                                   "formula": "X := C > 1", "params": "",
                                   "thresholds": {}, "adjust": "qfq",
                                   "asset_id": asset_id}}}


class TestLibraryIO(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.formula = FormulaStore(str(root / "formula.json"))
        self.m1 = StrategyStore(str(root / "m1.json"))
        self.scan = ScanStrategyStore(str(root / "scan.json"))
        self.backup = root / "backups"

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_and_build_current_bundle(self):
        self.formula.upsert(_fn("f1", "A", "X := C > 1"))
        m1_record = _bt()["payload"]
        m1_record.update({"id": "b1", "name": "策略",
                          "created_at": "", "updated_at": ""})
        self.m1.data["strategies"].append(m1_record)
        self.m1.data["results"]["b1"] = {"600000": {"total_trades": 1}}
        self.m1.save()
        self.scan.data["strategies"].append({
            "id": "s1", "name": "S", "config": _scan()["payload"]["config"],
            "created_at": "", "updated_at": "",
        })
        self.scan.save()
        functions, plans = collect_library(self.formula, self.m1, self.scan)
        self.assertEqual(len(functions), 1)
        self.assertEqual(len(plans), 2)
        bundle = build_current_bundle(include_functions=True, include_plans=True,
                                      formula_store=self.formula,
                                      strategy_store=self.m1,
                                      scan_store=self.scan)
        report = parse_bundle(bundle)
        self.assertTrue(report.section("functions").ok)
        self.assertTrue(report.section("plans").ok)

    def test_apply_import_backs_up_and_keeps_m1_results(self):
        self.formula.upsert(_fn("old", "旧", "X := C > 1"))
        self.m1.data["results"]["old"] = {"600000": {"total_trades": 9}}
        self.m1.save()
        bundle = build_bundle(
            [_fn("new", "新", "X := C > 2")], [_bt(asset_id="new")])
        report = parse_bundle(bundle)
        plan = plan_import(report, existing_functions=self.formula.all())
        applied = apply_import(plan, backup_root=self.backup,
                               formula_store=self.formula,
                               strategy_store=self.m1,
                               scan_store=self.scan)
        self.assertEqual(applied.functions_imported, 1)
        self.assertEqual(applied.plans_imported, 1)
        self.assertTrue(Path(applied.backup_dir, "manifest.json").exists())
        self.assertEqual(self.m1.data["results"]["old"]["600000"]["total_trades"], 9)
        self.assertEqual(self.formula.count(), 2)
        self.assertEqual(len(self.m1.data["strategies"]), 1)

    def test_plan_failure_restores_plan_files_but_keeps_functions(self):
        bundle = build_bundle([_fn("f1", "A", "X := C > 1")], [_scan()])
        report = parse_bundle(bundle)
        plan = plan_import(report)
        with patch.object(self.scan, "import_items", side_effect=OSError("boom")):
            applied = apply_import(plan, backup_root=self.backup,
                                   formula_store=self.formula,
                                   strategy_store=self.m1,
                                   scan_store=self.scan)
        self.assertEqual(applied.functions_imported, 1)
        self.assertEqual(applied.plans_imported, 0)
        self.assertIn("backtest", applied.restored)
        self.assertIn("scan", applied.restored)
        self.assertEqual(self.formula.count(), 1)
        self.assertEqual(len(self.scan.data["strategies"]), 0)

    def test_collect_library_plan_subset(self):
        self.m1.data["strategies"].append({
            "id": "b1", "name": "B", "payload": _bt()["payload"],
            "created_at": "", "updated_at": "",
        })
        self.m1.data["strategies"][0].update(_bt()["payload"])
        self.scan.data["strategies"].append({
            "id": "s1", "name": "S", "config": _scan()["payload"]["config"],
            "created_at": "", "updated_at": "",
        })
        self.m1.save()
        self.scan.save()
        _functions, plans = collect_library(
            self.formula, self.m1, self.scan, plan_ids=[("scan", "s1")])
        self.assertEqual([(p["kind"], p["id"]) for p in plans], [("scan", "s1")])

    def test_backup_can_be_created_without_existing_files(self):
        session = backup_library(self.backup, self.formula, self.m1, self.scan)
        self.assertTrue((session / "manifest.json").exists())
        self.assertEqual(json_load(session / "manifest.json")["files"]["formula"], "")


def json_load(path):
    import json
    return json.loads(Path(path).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
