import json
import unittest

from data.library_transfer import (BUNDLE_FORMAT, TransferError, build_bundle,
                                   parse_bundle, plan_import,
                                   plan_item_from_record, section_digest)


def _fn(fid="f1", name="均线", text="X := MA(C, 5) > MA(C, 10)"):
    return {
        "id": fid, "name": name,
        "segments": [{"text": text, "target": "main"}],
        "params_text": "", "source": "hub",
        "created_at": "2026-11-01 10:00:00",
        "updated_at": "2026-11-01 10:00:00",
        "used_at": "2026-11-02 10:00:00",  # 导出时应剥离
    }


def _bt(fid="b1", name="策略", asset_id="f1"):
    return {
        "kind": "backtest", "id": fid, "name": name,
        "payload": {
            "asset_id": asset_id,
            "segments": ["X := MA(C, 5) > MA(C, 10)"],
            "function": "X := MA(C, 5) > MA(C, 10)",
            "params_text": "",
            "condition_buy": {}, "condition_sell": {},
            "risk": {}, "index": {}, "fill": {},
            "start_date": "", "end_date": "", "symbol": "", "note": "",
        },
    }


def _scan(fid="s1", name="筛选", asset_id="f1"):
    return {
        "kind": "scan", "id": fid, "name": name,
        "payload": {"config": {
            "scope": 0, "index_code": "", "formula": "X := MA(C, 5) > MA(C, 10)",
            "params": "", "thresholds": {}, "adjust": "qfq", "asset_id": asset_id,
        }},
    }


class TestLibraryBundle(unittest.TestCase):
    def test_builds_two_independent_sections(self):
        bundle = build_bundle([_fn()], [_bt(), _scan()],
                              app_version="test", exported_at="2026-11-30")
        self.assertEqual(bundle["format"], BUNDLE_FORMAT)
        self.assertEqual(set(bundle["sections"]), {"functions", "plans"})
        report = parse_bundle(bundle)
        self.assertTrue(report.envelope_ok)
        self.assertTrue(report.section("functions").ok)
        self.assertTrue(report.section("plans").ok)
        self.assertEqual(report.section("functions").checksum_ok, True)
        self.assertEqual(report.section("plans").checksum_ok, True)
        self.assertNotIn("used_at", report.section("functions").items[0])

    def test_function_tamper_does_not_break_plans(self):
        bundle = build_bundle([_fn()], [_bt(), _scan()])
        bundle["sections"]["functions"]["items"][0]["name"] = "被改"
        report = parse_bundle(bundle)
        self.assertFalse(report.section("functions").ok)
        self.assertTrue(report.section("plans").ok)
        self.assertIn("checksum", {i.code for i in report.section("functions").issues})

    def test_plan_tamper_does_not_break_functions(self):
        bundle = build_bundle([_fn()], [_bt(), _scan()])
        bundle["sections"]["plans"]["items"][0]["name"] = "被改"
        report = parse_bundle(bundle)
        self.assertTrue(report.section("functions").ok)
        self.assertFalse(report.section("plans").ok)

    def test_newer_plan_schema_only_skips_plans(self):
        bundle = build_bundle([_fn()], [_bt()])
        section = bundle["sections"]["plans"]
        section["schema_version"] = 99
        bundle["integrity"]["plans"] = section_digest(section)
        report = parse_bundle(bundle)
        self.assertTrue(report.section("functions").ok)
        self.assertFalse(report.section("plans").compatible)
        self.assertFalse(report.section("plans").ok)

    def test_unknown_function_field_rejected(self):
        bundle = build_bundle([_fn()], [])
        bundle["sections"]["functions"]["items"][0]["payload"] = "x"
        bundle["integrity"]["functions"] = section_digest(bundle["sections"]["functions"])
        report = parse_bundle(bundle)
        self.assertFalse(report.section("functions").ok)
        self.assertIn("未知字段", report.section("functions").issues[0].message)

    def test_invalid_formula_is_reported_not_raised(self):
        bundle = build_bundle([_fn(text="C >")], [])
        report = parse_bundle(bundle)
        self.assertFalse(report.section("functions").ok)
        self.assertIn("语法", "；".join(i.message for i in report.section("functions").issues))

    def test_duplicate_json_key_rejected(self):
        raw = b'{"format":"jian.function-library","format":"x"}'
        report = parse_bundle(raw)
        self.assertFalse(report.envelope_ok)
        self.assertIn("重复", report.error)

    def test_export_rejects_unknown_top_level_function_field(self):
        bad = _fn()
        bad["evil"] = "x"
        with self.assertRaises(TransferError):
            build_bundle([bad], [])

    def test_at_least_one_section_required(self):
        with self.assertRaises(TransferError):
            build_bundle([], [], include_functions=False, include_plans=False)


class TestLibraryImportPlan(unittest.TestCase):
    def test_conflict_remaps_plan_asset_id(self):
        existing = [_fn(text="X := C > 1")]
        bundle = build_bundle([_fn(text="X := C > 2")], [_bt(asset_id="f1")])
        report = parse_bundle(bundle)
        plan = plan_import(report, existing_functions=existing)
        self.assertEqual(len(plan.functions), 1)
        new_id = plan.functions[0]["id"]
        self.assertNotEqual(new_id, "f1")
        self.assertEqual(plan.id_map["f1"], new_id)
        self.assertEqual(plan.plans[0]["payload"]["asset_id"], new_id)

    def test_missing_function_clears_asset_id_but_keeps_snapshot(self):
        bundle = build_bundle([_fn()], [_bt(asset_id="f1")])
        report = parse_bundle(bundle)
        plan = plan_import(report, include_functions=False)
        self.assertEqual(plan.functions, [])
        self.assertNotIn("asset_id", plan.plans[0]["payload"])
        self.assertEqual(plan.plans[0]["payload"]["segments"],
                         ["X := MA(C, 5) > MA(C, 10)"])
        self.assertTrue(any("失去函数关联" in w for w in plan.warnings))

    def test_function_checksum_failure_skips_functions_but_imports_plans(self):
        bundle = build_bundle([_fn()], [_bt()])
        bundle["sections"]["functions"]["items"][0]["name"] = "被改"
        report = parse_bundle(bundle)
        plan = plan_import(report)
        self.assertEqual(plan.functions, [])
        self.assertEqual(len(plan.plans), 1)
        self.assertNotIn("asset_id", plan.plans[0]["payload"])

    def test_plan_name_conflict_gets_suffix(self):
        existing = [_bt(fid="old", name="策略", asset_id="")]
        existing[0]["payload"]["note"] = "旧内容"
        bundle = build_bundle([], [_bt(asset_id="")])
        report = parse_bundle(bundle)
        plan = plan_import(report, existing_plans=existing, include_functions=False)
        self.assertEqual(plan.plans[0]["name"], "策略 ·导入")

    def test_json_roundtrip_bytes(self):
        bundle = build_bundle([_fn()], [_bt()])
        report = parse_bundle(json.dumps(bundle, ensure_ascii=False).encode("utf-8"))
        self.assertTrue(report.section("functions").ok)
        self.assertTrue(report.section("plans").ok)

    def test_store_record_adapter_keeps_plans_and_drops_results(self):
        m1 = _bt()["payload"]
        m1.update({"id": "m1", "name": "策略", "created_at": "c",
                   "updated_at": "u", "results": {"600000": {}}})
        item = plan_item_from_record("backtest", m1)
        self.assertEqual(item["kind"], "backtest")
        self.assertNotIn("results", item["payload"])
        scan = {"id": "s1", "name": "筛选", "created_at": "c",
                "updated_at": "u", "config": _scan()["payload"]["config"]}
        scan_item = plan_item_from_record("scan", scan)
        self.assertEqual(scan_item["payload"]["config"]["asset_id"], "f1")


if __name__ == "__main__":
    unittest.main()
