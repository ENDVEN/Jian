"""国内指数自算与逐日对账（阶段 C 试点）纯计算 / 服务单测（★2.49）。"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from unittest import mock

import pandas as pd

from config import settings
from core.index_valuation_self import (
    INDEX_SELF_COLUMNS, aggregate_index_valuation, apply_audit_to_primary_state,
    apply_manual_confirm, apply_manual_revert, compare_index_snapshot,
    constituent_six_code, default_primary_state, primary_source_label,
    summarize_index_audit, switch_decision,
)
from data.index_valuation_detail import _atomic_write_json
from data.index_valuation_history import (
    HISTORY_COLUMNS, ZONE_INDEX_VALUATION_HISTORY,
)
from data.index_valuation_self import (
    SELF_HISTORY_COLUMNS, ZONE_INDEX_VALUATION_SELF, IndexValuationSelfService,
    read_primary_state, write_primary_state,
)
from data.lake_schema import SCHEMA
from data.market_db import get_lake
from data.pack_registry import asset_for, packable_assets


def _reports(symbol="600519", eps_last=1.8, bps=8.0, roe=12.5):
    return [
        {"symbol": symbol, "report_date": "2025-09-30", "announce_date": "2025-10-25",
         "eps": 1.0, "net_assets_ps": bps - 1.0, "roe": 10.0},
        {"symbol": symbol, "report_date": "2025-12-31", "announce_date": "2026-03-20",
         "eps": 2.0, "net_assets_ps": bps, "roe": roe},
        {"symbol": symbol, "report_date": "2026-03-31", "announce_date": "2026-04-25",
         "eps": 0.6, "net_assets_ps": bps, "roe": 3.0},
        {"symbol": symbol, "report_date": "2026-06-30", "announce_date": "2026-08-20",
         "eps": 1.2, "net_assets_ps": bps, "roe": 6.0},
        {"symbol": symbol, "report_date": "2026-09-30", "announce_date": "2026-10-25",
         "eps": eps_last, "net_assets_ps": bps, "roe": roe},
    ]


class TestIndexValuationSelfCore(unittest.TestCase):
    def test_constituent_six_code(self):
        self.assertEqual(constituent_six_code("601899.SH"), "601899")
        self.assertEqual(constituent_six_code("000001.sz"), "000001")
        self.assertEqual(constituent_six_code("sh600000"), "600000")
        self.assertEqual(constituent_six_code("600519"), "600519")
        self.assertEqual(constituent_six_code("000811.CSI"), "")
        self.assertEqual(constituent_six_code(""), "")

    def test_aggregate_weighted_harmonic_coverage_and_loss(self):
        consts = [
            {"code": "600519.SH", "name": "样本A", "weight_pct": 60.0},
            {"code": "000001.SZ", "name": "样本B", "weight_pct": 40.0},
            {"code": "600000.SH", "name": "样本C", "weight_pct": 0.0},
        ]
        results = {
            "600519": {"pe": 10.0, "pb": 2.0, "roe": 0.12, "xilv": 2.0},
            "000001": {"pe": None, "pb": 4.0, "roe": 0.20, "xilv": None},
        }
        agg = aggregate_index_valuation(consts, results, date="2026-12-17")
        # PE: 亏损成分剔除（仅 A 纳入）；PB: 加权调和（A/B 均纳入）
        self.assertAlmostEqual(agg["pe"], 10.0)
        self.assertAlmostEqual(agg["pb"], 1.0 / ((0.6 / 2.0) + (0.4 / 4.0)))
        self.assertAlmostEqual(agg["roe"], 0.12 * 0.6 + 0.20 * 0.4)
        self.assertAlmostEqual(agg["xilv"], 2.0)
        self.assertEqual(agg["stock_count"], 2)
        self.assertEqual(agg["pe_count"], 1)
        self.assertEqual(agg["pb_count"], 2)
        self.assertAlmostEqual(agg["pe_weight_pct"], 60.0)
        self.assertAlmostEqual(agg["pb_weight_pct"], 100.0)
        self.assertEqual(agg["source"], "self_calc")
        self.assertEqual(agg["weight_basis"], "constituent_weight_fallback")
        self.assertEqual(set(INDEX_SELF_COLUMNS), set(SELF_HISTORY_COLUMNS))
        # 全部无权重 / 无结果 ⇒ 全 None，不填 0
        empty = aggregate_index_valuation(
            [{"code": "600519", "weight_pct": None}], {"600519": {"pe": 10.0}})
        self.assertIsNone(empty["pe"])
        self.assertIn("权重", empty["reason"])
        no_data = aggregate_index_valuation(
            [{"code": "600519", "weight_pct": 100.0}], {})
        self.assertIsNone(no_data["pb"])
        self.assertEqual(no_data["stock_count"], 1)
        self.assertIn("600519", no_data["missing_symbols"])

    def test_aggregate_market_cap_weights_calibration_and_fallback(self):
        consts = [
            {"code": "600519.SH", "name": "A", "weight_pct": 60.0},
            {"code": "000001.SZ", "name": "B", "weight_pct": 40.0},
        ]
        results = {
            "600519": {"price": 10.0, "pe": 10.0, "pb": 1.0,
                       "roe": 0.10, "xilv": 2.0},
            "000001": {"price": 20.0, "pe": 20.0, "pb": 2.0,
                       "roe": 0.20, "xilv": 4.0},
        }
        # 总股本：A=5 → 总市值 50；B=1 → 总市值 20（与成分权重 60/40 不同）
        agg = aggregate_index_valuation(
            consts, results, date="2026-12-17",
            total_shares={"600519": 5.0, "000001": 1.0})
        self.assertEqual(agg["weight_basis"], "market_cap")
        # PE/PB 用总市值权重（50/70、20/70）加权调和平均
        self.assertAlmostEqual(agg["pe"], 70.0 / (50.0 / 10.0 + 20.0 / 20.0))
        self.assertAlmostEqual(agg["pb"], 70.0 / (50.0 / 1.0 + 20.0 / 2.0))
        # ROE / 股息率仍用成分权重
        self.assertAlmostEqual(agg["roe"], 0.10 * 0.6 + 0.20 * 0.4)
        self.assertAlmostEqual(agg["xilv"], 2.0 * 0.6 + 4.0 * 0.4)
        self.assertAlmostEqual(agg["pe_weight_pct"], 100.0)
        self.assertAlmostEqual(agg["pb_weight_pct"], 100.0)
        self.assertAlmostEqual(agg["covered_weight_pct"], 100.0)
        # 总股本不全（缺 B）⇒ 明确回退成分权重口径，不静默混用
        fb = aggregate_index_valuation(
            consts, results, date="2026-12-17",
            total_shares={"600519": 5.0})
        self.assertEqual(fb["weight_basis"], "constituent_weight_fallback")
        self.assertAlmostEqual(fb["pe"], 100.0 / (60.0 / 10.0 + 40.0 / 20.0))
        self.assertAlmostEqual(fb["pb"], 100.0 / (60.0 / 1.0 + 40.0 / 2.0))
        self.assertIn("总股本", fb["reason"])

    def test_compare_index_snapshot_statuses(self):
        calc = {"date": "2026-12-17", "pe": 10.0, "pb": 2.0, "roe": 0.12,
                "xilv": 2.0, "pe_weight_pct": 100.0, "pb_weight_pct": 100.0,
                "roe_weight_pct": 100.0, "covered_weight_pct": 100.0}
        ref = {"pe": 10.2, "pb": 2.02, "roe": 0.121, "xilv": 2.05}
        ok = compare_index_snapshot(calc, ref)
        self.assertEqual(ok["status"], "validated")
        self.assertAlmostEqual(ok["pe_rel"], 0.2 / 10.2, places=6)
        self.assertAlmostEqual(ok["roe_diff_pp"], 0.1, places=6)
        # mismatch
        bad = compare_index_snapshot(dict(calc, pe=20.0), ref)
        self.assertEqual(bad["status"], "mismatch")
        # 核心指标缺失 ⇒ pending
        miss = compare_index_snapshot(dict(calc, pe=None), ref)
        self.assertEqual(miss["status"], "pending")
        self.assertIn("pe", miss["missing_metrics"])
        # 成分数据覆盖不足 ⇒ pending（不拿少量成分冒充全指数）；指标有效权重低不直接阻断
        low_cov = compare_index_snapshot(dict(calc, covered_weight_pct=80.0), ref)
        self.assertEqual(low_cov["status"], "pending")
        loss_excluded = compare_index_snapshot(dict(calc, pe_weight_pct=85.0), ref)
        self.assertEqual(loss_excluded["status"], "validated")
        # 股息率自算缺失 ⇒ warning 但不阻断核心已验证（当前无分红底稿的诚实标注）
        no_div = compare_index_snapshot(dict(calc, xilv=None), ref)
        self.assertEqual(no_div["status"], "validated")
        self.assertIn("xilv_missing", no_div["warnings"])
        self.assertIsNone(no_div["xilv_diff_pp"])

    def test_summarize_switch_gate_and_decision(self):
        recs = [{"date": f"2026-11-{i + 1:02d}", "status": "validated",
                 "pe_rel": 0.01, "pb_rel": 0.01, "roe_diff_pp": 0.2}
                for i in range(20)]
        summary = summarize_index_audit(recs)
        self.assertEqual(summary["counts"]["validated"], 20)
        self.assertEqual(summary["trailing_validated_days"], 20)
        self.assertTrue(summary["switch_ready"])
        self.assertTrue(summary["manual_confirmation_required"])
        self.assertTrue(switch_decision(summary)["ready"])
        self.assertEqual(switch_decision(summary)["recommended_primary_source"], "self_calc")
        # 少一天 ⇒ 未达标
        s19 = summarize_index_audit(recs[:19])
        self.assertFalse(s19["switch_ready"])
        self.assertEqual(switch_decision(s19)["recommended_primary_source"], "external")
        # 出现 mismatch ⇒ 不达标
        bad = recs[:-1] + [dict(recs[-1], status="mismatch", pe_rel=0.5)]
        sbad = summarize_index_audit(bad)
        self.assertEqual(sbad["counts"]["mismatch"], 1)
        self.assertFalse(sbad["switch_ready"])
        # 中位误差超目标（3%）⇒ 不达标
        high = [dict(r, pe_rel=0.04, pb_rel=0.04) for r in recs]
        self.assertFalse(summarize_index_audit(high)["switch_ready"])

    def test_primary_state_confirm_gate_and_auto_fallback(self):
        recs = [{"date": f"2026-11-{i + 1:02d}", "status": "validated",
                 "pe_rel": 0.01, "pb_rel": 0.01, "roe_diff_pp": 0.2}
                for i in range(20)]
        summary = summarize_index_audit(recs)
        st = default_primary_state("000811.CSI")
        self.assertEqual(st["primary_source"], "external")
        self.assertEqual(primary_source_label(st), "外部源 · 本地缓存")
        # 外部主源即使达标也只更新审计字段，绝不自动切
        st2 = apply_audit_to_primary_state(st, summary, recs,
                                           now="2026-12-18 10:00:00",
                                           code="000811.CSI")
        self.assertEqual(st2["primary_source"], "external")
        self.assertEqual(st2["trailing_validated_days"], 20)
        # 未确认 ⇒ 拒绝；confirm 门未满足也拒绝
        ok, st_no, reason = apply_manual_confirm(st2, summarize_index_audit(recs[:19]),
                                                 now="2026-12-18 10:00:01",
                                                 code="000811.CSI")
        self.assertFalse(ok)
        self.assertIn("连续", reason)
        self.assertEqual(st_no["primary_source"], "external")
        ok, st3, reason = apply_manual_confirm(
            st2, summary, now="2026-12-18 10:00:02", code="000811.CSI",
            switch_date="2026-12-17")
        self.assertTrue(ok)
        self.assertEqual(reason, "")
        self.assertEqual(st3["primary_source"], "self_calc")
        self.assertEqual(st3["switch_date"], "2026-12-17")
        self.assertEqual(primary_source_label(st3), "本地自算 · 外部校验")
        self.assertEqual(st3["history"][-1]["action"], "confirm_switch")
        self.assertEqual(switch_decision(summary, st3)["primary_source"], "self_calc")
        self.assertEqual(switch_decision(summary, st3)["recommended_primary_source"],
                         "self_calc")
        # 主动自算主源继续 validated ⇒ 保持
        kept = apply_audit_to_primary_state(st3, summary, recs,
                                            now="2026-12-18 11:00:00",
                                            code="000811.CSI")
        self.assertEqual(kept["primary_source"], "self_calc")
        self.assertFalse(kept["fallback"])
        # 最新校验日 mismatch ⇒ 立即自动回退外部并记事件
        bad_recs = recs + [{"date": "2026-12-18", "status": "mismatch",
                            "pe_rel": 0.5, "pb_rel": 0.01, "roe_diff_pp": 0.2}]
        bad_sum = summarize_index_audit(bad_recs)
        fell = apply_audit_to_primary_state(kept, bad_sum, bad_recs,
                                            now="2026-12-18 11:05:00",
                                            code="000811.CSI")
        self.assertEqual(fell["primary_source"], "external")
        self.assertTrue(fell["fallback"])
        self.assertIn("mismatch", fell["fallback_reason"])
        self.assertEqual(primary_source_label(fell), "外部源 · 自算异常已回退")
        self.assertEqual(fell["history"][-1]["action"], "auto_fallback")
        self.assertEqual(fell["history"][-1]["from"], "self_calc")
        self.assertEqual(switch_decision(bad_sum, fell)["recommended_primary_source"],
                         "external")
        self.assertEqual(switch_decision(bad_sum, fell)["primary_source"], "external")
        # 最新 pending（未通过）也回退
        pend_recs = recs + [{"date": "2026-12-18", "status": "pending",
                             "pe_rel": None, "pb_rel": 0.01, "roe_diff_pp": 0.2}]
        fell2 = apply_audit_to_primary_state(
            kept, summarize_index_audit(pend_recs), pend_recs,
            now="2026-12-18 11:06:00", code="000811.CSI")
        self.assertEqual(fell2["primary_source"], "external")
        self.assertIn("pending", fell2["fallback_reason"])
        # 人工 revert（从自算主源）也可随时回退 + 记历史
        reverted = apply_manual_revert(st3, now="2026-12-18 11:10:00",
                                       reason="测试回退")
        self.assertEqual(reverted["primary_source"], "external")
        self.assertFalse(reverted["fallback"])
        self.assertEqual(reverted["history"][-1]["action"], "manual_revert")


class TestIndexValuationSelfService(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_idx_self_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()
        self.now = datetime(2026, 12, 18, 10, 0, 0)
        # 财报：两只成分股（各 5 季度）
        rows = []
        for sym, eps_last, bps, roe in (
                ("600519", 1.8, 8.0, 12.5), ("000001", 1.4, 5.0, 9.0)):
            for r in _reports(sym, eps_last=eps_last, bps=bps, roe=roe):
                rows.append({**r, "name": sym, "revenue": None, "net_profit": None,
                             "source": "test", "fetched_at": "2026-10-25 10:00:00"})
        for rd in ("2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"):
            df = pd.DataFrame([r for r in rows if r["report_date"] == rd])
            self.assertTrue(self.lake.save_data("fin_report", rd, df))
        # 不复权日线：两天
        for sym, closes in (("600519", [28.0, 30.0]), ("000001", [12.0, 13.0])):
            raw = pd.DataFrame({
                "date": ["2026-12-16", "2026-12-17"],
                "open": closes, "high": closes, "low": closes, "close": closes,
                "volume": [1000.0, 1200.0],
            })
            self.assertTrue(self.lake.save_data("kline_daily_raw", sym, raw))
        # 成分股缓存（代码带后缀，验证规范化）
        cache = os.path.join(settings.USER_DATA_DIR, "index_detail", "constituents",
                             "000811.CSI.json")
        _atomic_write_json(cache, {
            "ok": True, "code": "000811.CSI",
            "fetched_at": "2026-12-17 18:00:00",
            "stocks": [
                {"code": "600519.SH", "name": "贵州茅台", "weight_pct": 60.0},
                {"code": "000001.SZ", "name": "平安银行", "weight_pct": 40.0},
            ],
            "industries": [],
        })
        self.svc = IndexValuationSelfService(lake=self.lake, now_fn=lambda: self.now)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        self._tmp.cleanup()

    def test_compute_record_idempotent_and_audit_actual_vs_diagnostic(self):
        self.assertIn(ZONE_INDEX_VALUATION_SELF, SCHEMA)
        # ★2.60：指数自算历史与主源状态作为「本地备份」资产纳入离线包（非公开默认包）
        self.assertIn("index_valuation_self", packable_assets())
        self.assertEqual(asset_for("index_valuation_self").category, "local_backup")
        self.assertIn(".primary.json", asset_for("index_valuation_self").sidecars)
        snap = self.svc.compute_snapshot("000811.CSI", "2026-12-17")
        self.assertEqual(snap["date"], "2026-12-17")
        self.assertIsNotNone(snap["pe"])
        self.assertIsNotNone(snap["pb"])
        self.assertIsNotNone(snap["roe"])
        # 指数 ROE 采用个股 TTM ROE = EPS_TTM ÷ BPS（加权平均）
        self.assertAlmostEqual(snap["roe"], 2.8 / 8.0 * 0.6 + (2.0 + 1.4 - 1.0) / 5.0 * 0.4,
                               places=6)
        self.assertAlmostEqual(snap["pe_weight_pct"], 100.0)
        self.assertEqual(snap["stock_count"], 2)

        # 写入实际自算历史：首次 added / 重复 skipped
        r1 = self.svc.record_snapshot("000811.CSI", "2026-12-17", snap)
        self.assertEqual(r1["status"], "added")
        r2 = self.svc.record_snapshot("000811.CSI", "2026-12-17", snap)
        self.assertEqual(r2["status"], "skipped")
        hist = self.svc.load_history("000811.CSI")
        self.assertEqual(len(hist), 1)

        # 外部历史底稿：两日，与自算略有误差
        ext_rows = []
        for day, pe, pb in (("2026-12-16", 10.2, 3.6), ("2026-12-17", snap["pe"] * 1.01,
                                                          snap["pb"] * 1.01)):
            ext_rows.append({
                "date": day, "pe": pe, "pb": pb, "xilv": 2.0,
                "roe": snap["roe"], "close": 6000.0,
                "source": "参考站历史接口", "fetched_at": "2026-12-18 10:00:00",
            })
        ext = pd.DataFrame(ext_rows)[HISTORY_COLUMNS]
        self.assertTrue(self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY,
                                            "000811.CSI", ext))

        # 实际审计（仅 1 天积累 ⇒ pending 且未达 20 日门槛）
        rep = self.svc.audit("000811.CSI", asof="2026-12-17", record=False)
        self.assertFalse(rep["diagnostic"])
        self.assertEqual(rep["record_count"], 1)
        self.assertEqual(rep["records"][0]["status"], "validated")
        self.assertFalse(rep["summary"]["switch_ready"])
        self.assertEqual(rep["switch_decision"]["recommended_primary_source"], "external")

        # 诊断回溯（2 日，静态当前权重）：不计入切换门槛、不写自算历史
        before = len(self.svc.load_history("000811.CSI"))
        diag = self.svc.audit("000811.CSI", lookback_days=2, record=False)
        self.assertTrue(diag["diagnostic"])
        self.assertEqual(diag["record_count"], 2)
        self.assertTrue(all(r["diagnostic"] for r in diag["records"]))
        self.assertFalse(diag["summary"]["switch_ready"])
        self.assertFalse(diag["switch_decision"]["ready"])
        self.assertEqual(len(self.svc.load_history("000811.CSI")), before)
        # 诊断中 2026-12-16 的 PB 参考 3.6 vs 自算约 3.5 ⇒ pending 也可接受；但必须不含混源
        self.assertTrue(all(r["source"] == "self_calc" for r in diag["records"]))
        # 股息率自算缺失在诊断/实际中都要显式标注
        self.assertTrue(any("xilv_missing" in (r.get("warnings") or [])
                            for r in diag["records"]))
        # 试点每日记录入口：有成分缓存时幂等；无缓存指数跳过不报错
        out = self.svc.record_pilot_snapshots(codes=["000811.CSI", "HSTECH.HI"],
                                              asof="2026-12-17")
        self.assertEqual(out["000811.CSI"], "skipped")
        self.assertEqual(out["HSTECH.HI"], "no_constituents")

    def test_total_shares_and_market_cap_weight_basis(self):
        # 本地 valuation 快照（2026-12-17）与当日 raw 收盘 → 推导总股本 100 / 200
        val = pd.DataFrame([
            {"symbol": "600519", "date": "2026-12-17", "pe": 10.0, "pb": 3.75,
             "total_mktcap": 3000.0, "source": "test", "fetched_at": "2026-12-17"},
            {"symbol": "000001", "date": "2026-12-17", "pe": 10.0, "pb": 2.6,
             "total_mktcap": 2600.0, "source": "test", "fetched_at": "2026-12-17"},
        ])
        self.assertTrue(self.lake.save_data("valuation", "2026-12-17", val))
        svc = IndexValuationSelfService(lake=self.lake, now_fn=lambda: self.now)
        shares = svc.total_shares_for(svc.load_constituents("000811.CSI"))
        self.assertAlmostEqual(shares["600519"], 100.0)
        self.assertAlmostEqual(shares["000001"], 200.0)
        snap = svc.compute_snapshot("000811.CSI", "2026-12-17")
        self.assertEqual(snap["weight_basis"], "market_cap")
        # 总市值权重 3000 / 2600（而非成分权重 60 / 40）
        weights = {"600519": 3000.0, "000001": 2600.0}
        rs = {}
        reports = svc._stock._report_index()
        for sym in weights:
            rs[sym] = svc._stock.calc_symbol(sym, "2026-12-17",
                                             reports=reports.get(sym, []),
                                             record=False)
        pe_pairs = [(w, rs[s]["pe"]) for s, w in weights.items()]
        pb_pairs = [(w, rs[s]["pb"]) for s, w in weights.items()]
        self.assertAlmostEqual(
            snap["pe"], sum(w for w, _ in pe_pairs) / sum(w / v for w, v in pe_pairs))
        self.assertAlmostEqual(
            snap["pb"], sum(w for w, _ in pb_pairs) / sum(w / v for w, v in pb_pairs))
        # ROE 仍用成分权重（60/40），口径为个股 TTM ROE = EPS_TTM ÷ 每股净资产
        def _ttm_roe(r):
            return r["eps_ttm"] / r["net_assets_ps"]
        roe_expected = _ttm_roe(rs["600519"]) * 0.6 + _ttm_roe(rs["000001"]) * 0.4
        self.assertAlmostEqual(snap["roe"], roe_expected)

    def test_primary_state_service_confirm_fallback_revert_and_table_override(self):
        # 20 个交易日 raw/自算/外源均 validated → 满足切换门槛
        dates = [d.strftime("%Y-%m-%d")
                 for d in pd.bdate_range(end="2026-12-17", periods=20)]
        for sym, px in (("600519", 30.0), ("000001", 13.0)):
            raw = pd.DataFrame({
                "date": dates, "open": [px] * len(dates),
                "high": [px] * len(dates), "low": [px] * len(dates),
                "close": [px] * len(dates), "volume": [1000.0] * len(dates),
            })
            self.assertTrue(self.lake.save_data("kline_daily_raw", sym, raw))
        base_snap = self.svc.compute_snapshot("000811.CSI", dates[-1])
        code = "000811.CSI"
        # 自算 20 日逐日记录
        for day in dates:
            snap_day = dict(base_snap, date=day)
            self.assertEqual(self.svc.record_snapshot(code, day, snap_day)["status"],
                             "added")
        # 外源历史与自算同日误差 0.5%（≤5%）；xilv 同时留空避免无底稿 warning 干扰
        ext_rows = []
        for day in dates:
            ext_rows.append({
                "date": day, "pe": base_snap["pe"] * 1.005,
                "pb": base_snap["pb"] * 1.005, "xilv": None,
                "roe": base_snap["roe"], "close": 6000.0,
                "source": "参考站历史接口", "fetched_at": "2026-12-18 10:00:00",
            })
        ext = pd.DataFrame(ext_rows)[HISTORY_COLUMNS]
        self.assertTrue(self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY, code, ext))

        rep = self.svc.audit(code, asof=dates[-1], record=False)
        self.assertTrue(rep["summary"]["switch_ready"])
        self.assertEqual(rep["primary_state"]["primary_source"], "external")
        # 不给 confirm 标志：拒绝且不切
        denied = self.svc.confirm_switch(code, confirm=False, asof=dates[-1])
        self.assertFalse(denied["ok"])
        self.assertEqual(self.svc.load_primary_state(code)["primary_source"],
                         "external")
        # 人工确认 → 切自算主源并持久化
        ok = self.svc.confirm_switch(code, confirm=True, asof=dates[-1])
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["primary_state"]["primary_source"], "self_calc")
        self.assertEqual(ok["primary_state"]["switch_date"], dates[-1])
        fresh = IndexValuationSelfService(lake=self.lake, now_fn=lambda: self.now)
        st = fresh.load_primary_state(code)
        self.assertEqual(st["primary_source"], "self_calc")
        self.assertEqual(st["history"][-1]["action"], "confirm_switch")
        self.assertEqual(fresh.primary_status(code)["label"], "本地自算 · 外部校验")

        # 主表行改用本地自算值 + 本地历史重算分位 + 来源标签
        from data.index_valuation_service import IndexValuationService
        row = {"kind": "index", "code": code, "name": "细分有色",
               "recommand": "pb", "pe": base_snap["pe"] * 1.2,
               "pb": base_snap["pb"] * 1.2, "xilv": None, "roe": 0.5,
               "pe_pct": 50.0, "pb_pct": 50.0, "xilv_pct": None,
               "update_time": dates[-1], "source": "参考站接口",
               "not_applicable": False, "stale": False}
        ivs = IndexValuationService(lake=self.lake, now_fn=lambda: self.now)
        got = ivs._apply_primary_sources([row])[0]
        self.assertEqual(got["primary_source"], "self_calc")
        self.assertEqual(got["valuation_source"], "self_calc")
        self.assertEqual(got["source"], "本地自算 · 外部校验")
        self.assertAlmostEqual(got["pe"], base_snap["pe"])
        self.assertAlmostEqual(got["pb"], base_snap["pb"])
        self.assertIsNotNone(got["pb_pct"])
        overview = ivs.pilot_primary_overview([code])
        self.assertEqual(overview[0]["primary_source"], "self_calc")

        # 外源最新日变 mismatch → 自动回退外部并持久化
        ext_bad = ext.copy()
        ext_bad.loc[ext_bad["date"] == dates[-1], "pe"] = base_snap["pe"] * 1.5
        self.assertTrue(self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY, code,
                                            ext_bad[HISTORY_COLUMNS]))
        rep2 = fresh.audit(code, asof=dates[-1], record=False)
        st2 = fresh.load_primary_state(code)
        self.assertEqual(st2["primary_source"], "external")
        self.assertTrue(st2["fallback"])
        self.assertEqual(st2["history"][-1]["action"], "auto_fallback")
        self.assertEqual(rep2["primary_source_label"], "外部源 · 自算异常已回退")
        got2 = ivs._apply_primary_sources([dict(row)])[0]
        self.assertEqual(got2["primary_source"], "external")
        self.assertEqual(got2["primary_fallback"], "auto_fallback")

        # 人工 revert 路径（先恢复外源为可校验再确认后 revert）
        self.assertTrue(self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY, code, ext))
        ok2 = fresh.confirm_switch(code, confirm=True, asof=dates[-1])
        self.assertTrue(ok2["ok"])
        rev = fresh.revert_primary(code, reason="测试人工回退")
        self.assertTrue(rev["ok"])
        self.assertEqual(fresh.load_primary_state(code)["primary_source"], "external")
        self.assertEqual(fresh.load_primary_state(code)["history"][-1]["action"],
                         "manual_revert")

    def test_lru_helpers_bound_cache(self):
        """★2.59：服务缓存 LRU 命中刷新位置、超限只淘汰最旧键。"""
        from data.index_valuation_service import _lru_get, _lru_put
        cache: dict = {}
        for i in range(3):
            _lru_put(cache, i, i * 10, limit=2)
        self.assertEqual(list(cache.keys()), [1, 2])
        self.assertEqual(_lru_get(cache, 1), 10)
        self.assertEqual(list(cache.keys()), [2, 1])
        self.assertIsNone(_lru_get(cache, 999))
        _lru_put(cache, 3, 30, limit=2)
        self.assertEqual(list(cache.keys()), [1, 3])

    def test_apply_primary_sources_scans_sidecars_once(self):
        """★2.59 质量批次 2：主表行只读存在的 sidecar，不再对每行逐个 open。"""
        from data.index_valuation_service import IndexValuationService
        code = "000811.CSI"
        st = default_primary_state(code)
        st["last_audit_at"] = "2026-12-18 09:00:00"
        st["trailing_validated_days"] = 3
        self.assertTrue(write_primary_state(self.lake, code, st))
        ivs = IndexValuationService(lake=self.lake, now_fn=lambda: self.now)
        rows = [
            {"kind": "index", "code": code, "name": "细分有色"},
            {"kind": "index", "code": "000300.SH", "name": "沪深300"},
            {"kind": "index", "code": "930713.CSI", "name": "CS人工智"},
            {"kind": "watch", "code": code, "name": "自选"},
        ]
        with mock.patch("data.index_valuation_self.read_primary_state",
                        wraps=read_primary_state) as spy:
            got = ivs._apply_primary_sources(rows)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(got[0].get("primary_source"), "external")
        self.assertIn("primary_state", got[0])
        self.assertEqual(got[0]["primary_state"]["trailing_validated_days"], 3)
        self.assertNotIn("primary_state", got[1])
        self.assertNotIn("primary_state", got[2])
        self.assertNotIn("primary_state", got[3])
        # 非试点/无 sidecar 的 190 行不会触发文件打开（输出与逐行读等价：无 primary_state）
        got2 = ivs._apply_primary_sources(
            [{"kind": "index", "code": "000300.SH", "name": "沪深300"}])
        self.assertEqual(got2[0], {"kind": "index", "code": "000300.SH", "name": "沪深300"})

    def test_pilot_overview_and_maintenance_meta_cache_invalidate_on_mtime(self):
        """★2.59 质量批次 2：试点概览/维护回执按 mtime 缓存并自动失效。"""
        from data.index_valuation_service import IndexValuationService
        from data.self_calc_maintenance import SelfCalcMaintenanceService
        ivs = IndexValuationService(lake=self.lake, now_fn=lambda: self.now)
        first = ivs.pilot_primary_overview(["000811.CSI"])
        with mock.patch("data.index_valuation_self.read_primary_state",
                        side_effect=AssertionError("缓存命中不应重复读盘")):
            second = ivs.pilot_primary_overview(["000811.CSI"])
        self.assertEqual(first, second)
        st = default_primary_state("000811.CSI")
        st["last_audit_at"] = "2026-12-18 09:30:00"
        self.assertTrue(write_primary_state(self.lake, "000811.CSI", st))
        third = ivs.pilot_primary_overview(["000811.CSI"])
        self.assertNotEqual(third[0]["last_audit_at"], first[0]["last_audit_at"])
        # 维护回执写入后缓存自动失效
        ms = SelfCalcMaintenanceService(lake=self.lake, now_fn=lambda: self.now)
        self.assertEqual(ivs.maintenance_meta(), {})
        self.assertTrue(ms.save_meta({"last_attempt_at": "2026-12-18 09:00:00",
                                      "last_attempt_ok": True, "last_targets": 3}))
        self.assertEqual(ivs.maintenance_meta().get("last_targets"), 3)

    def test_self_history_codes_discovers_local_parquet_only(self):
        """★2.61 D3：本地已积累自算历史的指数自动发现（忽略 json/隐藏/临时文件）。"""
        from data.index_valuation_self import self_history_codes
        self.assertTrue(self.lake.save_data(
            ZONE_INDEX_VALUATION_SELF, "930632.CSI",
            pd.DataFrame([{"date": "2026-12-17", "pe": 14.0}])))
        folder = self.lake.folder_of(ZONE_INDEX_VALUATION_SELF)
        with open(os.path.join(folder, "maintenance.meta.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}")
        with open(os.path.join(folder, ".hidden.parquet"), "w",
                  encoding="utf-8") as fh:
            fh.write("")
        self.assertEqual(self_history_codes(self.lake), ["930632.CSI"])
        # D3 观测：试点主源概览默认纳入已有自算历史的指数（不限于固定试点列表）
        from data.index_valuation_service import IndexValuationService
        ivs = IndexValuationService(lake=self.lake, now_fn=lambda: self.now)
        overview = ivs.pilot_primary_overview()
        codes = [str(x.get("code") or "") for x in overview]
        self.assertIn("930632.CSI", codes)

    def test_constituent_scale_fallback_for_shares(self):
        # 无 valuation 快照时：用成分缓存 scale ÷ price 近似总股本，仍可走总市值权重
        cache = os.path.join(settings.USER_DATA_DIR, "index_detail", "constituents",
                             "000811.CSI.json")
        _atomic_write_json(cache, {
            "ok": True, "code": "000811.CSI",
            "fetched_at": "2026-12-17 18:00:00",
            "stocks": [
                {"code": "600519.SH", "name": "贵州茅台", "weight_pct": 60.0,
                 "scale": "300亿", "price": 30.0},
                {"code": "000001.SZ", "name": "平安银行", "weight_pct": 40.0,
                 "scale": "260亿", "price": 13.0},
            ],
            "industries": [],
        })
        svc = IndexValuationSelfService(lake=self.lake, now_fn=lambda: self.now)
        shares = svc.total_shares_for(svc.load_constituents("000811.CSI"))
        self.assertAlmostEqual(shares["600519"], 300e8 / 30.0)
        self.assertAlmostEqual(shares["000001"], 260e8 / 13.0)
        snap = svc.compute_snapshot("000811.CSI", "2026-12-17")
        self.assertEqual(snap["weight_basis"], "market_cap")


if __name__ == "__main__":
    unittest.main()
