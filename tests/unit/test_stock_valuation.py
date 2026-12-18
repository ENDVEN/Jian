"""本地个股估值自算（阶段 B）纯计算 / 数据服务 / 自选组合接入单测（★2.47）。"""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime

import pandas as pd

from config import settings
from core.index_valuation import is_not_applicable, valuation_band
from core.index_valuation_detail import percentile_rank
from core.stock_valuation import (
    SELF_CALC_SOURCE, aggregate_portfolio_valuation, calc_stock_valuation,
    compare_to_reference, select_asof_report, summarize_audit, ttm_eps,
)
from data.dividends import DividendService
from data.index_valuation_service import IndexValuationService
from data.lake_schema import STOCK_VALUATION_SELF, schema_for
from data.market_db import get_lake
from data.portfolio_store import PortfolioStore, members_from_entries, new_portfolio
from data.portfolio_valuation_self import (
    PORTFOLIO_SELF_COLUMNS, ZONE_PORTFOLIO_VALUATION_SELF, portfolio_file_id,
)
from data.stock_valuation_service import (
    ZONE_STOCK_VALUATION_SELF, StockValuationService,
)
from data.watchlist_store import WatchlistStore, make_entry
from scripts.backfill_stock_valuation import (
    _clean_symbols, backfill_dividends, backfill_fin_reports, quarter_ends,
)


def _reports(symbol="600519", net_assets_ps=8.0, roe=12.5):
    return [
        {"symbol": symbol, "report_date": "2025-09-30", "announce_date": "2025-10-25",
         "eps": 1.0, "net_assets_ps": net_assets_ps - 1.0, "roe": 10.0},
        {"symbol": symbol, "report_date": "2025-12-31", "announce_date": "2026-03-20",
         "eps": 2.0, "net_assets_ps": net_assets_ps, "roe": roe},
        {"symbol": symbol, "report_date": "2026-03-31", "announce_date": "2026-04-25",
         "eps": 0.6, "net_assets_ps": net_assets_ps, "roe": 3.0},
        {"symbol": symbol, "report_date": "2026-06-30", "announce_date": "2026-08-20",
         "eps": 1.2, "net_assets_ps": net_assets_ps, "roe": 6.0},
        {"symbol": symbol, "report_date": "2026-09-30", "announce_date": "2026-10-25",
         "eps": 1.8, "net_assets_ps": net_assets_ps, "roe": roe},
    ]


class TestStockValuationCore(unittest.TestCase):
    def test_ttm_eps_and_report_selection(self):
        reps = _reports()
        self.assertAlmostEqual(ttm_eps(reps, "2025-12-31"), 2.0)
        # 缺 2025-03-31 / 2025-06-30：Q1/Q2 TTM 不计算（不猜）
        self.assertIsNone(ttm_eps(reps, "2026-03-31"))
        self.assertAlmostEqual(ttm_eps(reps, "2026-09-30"), 2.0 + 1.8 - 1.0)
        # 缺去年同期 ⇒ 不计算
        self.assertIsNone(ttm_eps(reps, "2026-06-30"))
        self.assertIsNone(ttm_eps(reps, "2024-09-30"))
        # 历史时点：公告日未到不能用
        rep = select_asof_report(reps, "2026-10-01")
        self.assertEqual(rep["report_date"], "2026-06-30")
        rep2 = select_asof_report(reps, "2026-11-01")
        self.assertEqual(rep2["report_date"], "2026-09-30")
        self.assertIsNone(select_asof_report(reps, "2025-01-01"))

    def test_calc_stock_valuation_formula_loss_and_negative_book(self):
        reps = _reports()
        out = calc_stock_valuation(28.0, reps, "2026-11-01")
        self.assertAlmostEqual(out["eps_ttm"], 2.8)
        self.assertAlmostEqual(out["pe"], 10.0)
        self.assertAlmostEqual(out["pb"], 3.5)
        self.assertAlmostEqual(out["roe"], 0.125)
        self.assertEqual(out["source"], SELF_CALC_SOURCE)
        self.assertEqual(out["report_date"], "2026-09-30")
        # 公告日之前：只能看到 2026-06-30（缺 2025-06-30 ⇒ PE 不计算），PB 仍可算
        out2 = calc_stock_valuation(28.0, reps, "2026-10-01")
        self.assertIsNone(out2["pe"])
        self.assertAlmostEqual(out2["pb"], 3.5)
        self.assertIn("TTM", out2["reason"])
        # 亏损：默认 PE=None；可配置保留负值（仅调试/对比用）
        loss_reps = _reports()
        for r in loss_reps:
            r["eps"] = -abs(float(r["eps"]))
        loss = calc_stock_valuation(10.0, loss_reps, "2026-11-01")
        self.assertIsNone(loss["pe"])
        self.assertIn("亏损", loss["reason"])
        loss_neg = calc_stock_valuation(10.0, loss_reps, "2026-11-01",
                                        loss_as_na=False)
        self.assertIsNotNone(loss_neg["pe"])
        self.assertLess(loss_neg["pe"], 0)
        # 净资产为负/零 ⇒ PB=None（不给负 PB）
        neg_book = _reports(net_assets_ps=-1.0)
        nb = calc_stock_valuation(10.0, neg_book, "2026-11-01")
        self.assertIsNone(nb["pb"])
        zero_book = _reports(net_assets_ps=0.0)
        self.assertIsNone(calc_stock_valuation(10.0, zero_book, "2026-11-01")["pb"])
        # 缺价格 / 缺财报 / 股息率可选
        self.assertIsNone(calc_stock_valuation(None, reps, "2026-11-01")["pe"])
        self.assertIsNone(calc_stock_valuation(10.0, None, "2026-11-01")["pb"])
        div = calc_stock_valuation(28.0, reps, "2026-11-01", dividend_12m_ps=1.4)
        self.assertAlmostEqual(div["xilv"], 5.0)

    def test_aggregate_portfolio_harmonic_and_exclusions(self):
        comps = [
            {"weight": 1.0, "pe": 10.0, "pb": 2.0, "roe": 10.0, "xilv": 2.0},
            {"weight": 1.0, "pe": 20.0, "pb": 4.0, "roe": 20.0, "xilv": 0.0},
            {"weight": 2.0, "pe": -5.0, "pb": -1.0, "roe": None, "xilv": None},
            {"weight": 1.0, "pe": None, "pb": None, "roe": None, "xilv": None},
        ]
        agg = aggregate_portfolio_valuation(comps)
        self.assertAlmostEqual(agg["pe"], 1.0 / ((0.5 / 10.0) + (0.5 / 20.0)))
        self.assertAlmostEqual(agg["pb"], 1.0 / ((0.5 / 2.0) + (0.5 / 4.0)))
        self.assertAlmostEqual(agg["roe"], 15.0)
        self.assertAlmostEqual(agg["xilv"], 1.0)
        self.assertEqual(agg["components"], 4)
        self.assertEqual(agg["pe_count"], 2)
        self.assertEqual(agg["pb_count"], 2)
        self.assertEqual(agg["roe_count"], 2)
        empty = aggregate_portfolio_valuation([
            {"weight": 1.0, "pe": None, "pb": None, "roe": None},
            {"weight": 0.0, "pe": 10.0, "pb": 1.0, "roe": 1.0},
        ])
        self.assertIsNone(empty["pe"])
        self.assertIsNone(empty["pb"])

    def test_compare_and_summarize_audit(self):
        calc = {"pe": 10.0, "pb": 2.0, "roe": 12.5}
        ok = compare_to_reference(calc, {"pe": 10.1, "pb": 2.05})
        self.assertEqual(ok["status"], "validated")
        self.assertAlmostEqual(ok["pe_rel"], 0.1 / 10.1, places=6)
        bad = compare_to_reference(calc, {"pe": 20.0, "pb": 2.0})
        self.assertEqual(bad["status"], "mismatch")
        pending = compare_to_reference({"pe": None, "pb": None}, {"pe": 10.0, "pb": 2.0})
        self.assertEqual(pending["status"], "pending")
        mid = compare_to_reference(calc, {"pe": 11.0, "pb": 2.0})
        self.assertEqual(mid["status"], "pending")
        # 外部基准 PE 口径不同（动态 PE 非 TTM）⇒ PE 只参考，按 PB 判定
        pb_only = compare_to_reference(calc, {"pe": 20.0, "pb": 2.02},
                                       pe_comparable=False)
        self.assertEqual(pb_only["status"], "validated")
        self.assertFalse(pb_only["pe_comparable"])
        self.assertAlmostEqual(pb_only["pe_rel"], 0.5)
        self.assertAlmostEqual(pb_only["max_rel"], 0.02 / 2.02, places=6)
        summary = summarize_audit([
            {"symbol": "A", "status": "validated", "pe_rel": 0.01, "pb_rel": 0.02},
            {"symbol": "B", "status": "mismatch", "pe_rel": 0.20, "pb_rel": 0.01},
            {"symbol": "C", "status": "pending"},
        ])
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["counts"], {"validated": 1, "pending": 1, "mismatch": 1})
        self.assertEqual(summary["overall_status"], "mismatch")
        self.assertAlmostEqual(summary["pe"]["median"], 0.105, places=6)

    def test_core_flags_for_self_calc_rows(self):
        row = {"kind": "watch", "valuation_source": "self_calc", "not_applicable": False,
               "pe": 10.0, "pb": 2.0}
        self.assertFalse(is_not_applicable(row))
        self.assertEqual(valuation_band(row), "watch")
        plain = {"kind": "watch", "not_applicable": True}
        self.assertTrue(is_not_applicable(plain))


class TestStockValuationService(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_stock_val_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()
        self.now = datetime(2026, 12, 18, 10, 0, 0)
        # 5 个季度财报（覆盖 2026-09-30 TTM）
        rows = []
        for r in _reports("600519"):
            rows.append({**r, "name": "贵州茅台", "revenue": None, "net_profit": None,
                         "source": "test", "fetched_at": "2026-10-25 10:00:00"})
        for rd in ("2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"):
            df = pd.DataFrame([r for r in rows if r["report_date"] == rd])
            self.assertTrue(self.lake.save_data("fin_report", rd, df))
        # 不复权日线（含 2026-11-26 与 2026-12-17）
        raw = pd.DataFrame({
            "date": ["2026-11-26", "2026-12-17"], "open": [27.5, 29.5],
            "high": [28.5, 30.5], "low": [27.0, 29.0],
            "close": [28.0, 30.0], "volume": [1000.0, 1200.0],
        })
        self.assertTrue(self.lake.save_data("kline_daily_raw", "600519", raw))
        # 外部估值快照（对账基准）
        val = pd.DataFrame([{
            "symbol": "600519", "date": "2026-11-26", "pe": 10.2, "pb": 3.5,
            "total_mktcap": 1.0e12, "source": "test", "fetched_at": "2026-11-26 20:00:00",
        }])
        self.assertTrue(self.lake.save_data("valuation", "2026-11-26", val))
        self.svc = StockValuationService(lake=self.lake, now_fn=lambda: self.now)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        self._tmp.cleanup()

    def test_latest_calc_record_history_and_percentile(self):
        vals = self.svc.latest_valuations(["600519", "510300", "000001"],
                                          record=True)
        self.assertIn("600519", vals)
        self.assertNotIn("510300", vals)   # ETF 不适用个股估值
        r = vals["600519"]
        self.assertEqual(r["date"], "2026-12-17")
        self.assertAlmostEqual(r["pe"], 30.0 / 2.8)
        self.assertAlmostEqual(r["pb"], 30.0 / 8.0)
        self.assertAlmostEqual(r["roe"], 0.125)
        self.assertIsNone(r["pe_pct"])     # 历史不足 20 日不展示分位
        hist = self.svc.load_history("600519")
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist["source"].iloc[0], SELF_CALC_SOURCE)
        # 幂等：同一天重复算不追加
        self.svc.latest_valuations(["600519"], record=False)
        self.assertEqual(self.svc.append_history("600519", {
            "date": "2026-12-17", "pe": r["pe"], "pb": r["pb"], "roe": r["roe"],
            "close": 30.0, "eps_ttm": 2.8, "net_assets_ps": 8.0,
            "report_date": "2026-09-30", "announce_date": "2026-10-25",
        }), "skipped")
        self.assertEqual(len(self.svc.load_history("600519")), 1)
        # 补 20 天历史后：分位展示且按历史重算
        for i in range(20):
            day = f"2026-11-{i + 1:02d}" if i < 20 else ""
            if not day:
                continue
            self.svc.append_history("600519", {
                "date": day, "pe": 8.0 + i * 0.5, "pb": 2.0 + i * 0.05,
                "roe": 12.5, "close": 28.0, "eps_ttm": 2.8,
                "net_assets_ps": 8.0, "report_date": "2026-09-30",
                "announce_date": "2026-10-25",
            })
        vals2 = self.svc.latest_valuations(["600519"], record=False)
        r2 = vals2["600519"]
        self.assertGreaterEqual(r2["history_n"], 20)
        self.assertIsNotNone(r2["pe_pct"])
        pe_hist = [8.0 + i * 0.5 for i in range(20)] + [30.0 / 2.8]
        self.assertAlmostEqual(r2["pe_pct"], percentile_rank(30.0 / 2.8, pe_hist),
                               places=6)

    def test_audit_status_and_errors(self):
        report = self.svc.audit(["600519"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["asof"], "2026-11-26")
        rec = report["records"][0]
        self.assertEqual(rec["status"], "validated")
        self.assertAlmostEqual(rec["calc_pe"], 10.0, places=6)
        self.assertAlmostEqual(rec["calc_pb"], 3.5, places=6)
        self.assertEqual(report["summary"]["counts"]["validated"], 1)
        self.assertEqual(report["summary"]["overall_status"], "validated")
        # 外部快照差异过大 ⇒ mismatch
        val = self.lake.load_data("valuation", "2026-11-26")
        val.loc[0, "pe"] = 20.0
        self.assertTrue(self.lake.save_data("valuation", "2026-11-26", val))
        rep2 = self.svc.audit(["600519"])
        self.assertEqual(rep2["records"][0]["status"], "mismatch")
        self.assertEqual(rep2["summary"]["overall_status"], "mismatch")
        # 东财 valuation 快照 PE 定义为动态 PE（非 TTM）：PE 仅参考，PB 仍一致 ⇒ validated
        val.loc[0, "source"] = "eastmoney_ulist"
        self.assertTrue(self.lake.save_data("valuation", "2026-11-26", val))
        rep2b = self.svc.audit(["600519"])
        self.assertFalse(rep2b["pe_comparable"])
        self.assertEqual(rep2b["records"][0]["status"], "validated")
        self.assertIn("PE", rep2b["benchmark_note"])
        self.assertEqual(rep2b["summary"]["overall_status"], "validated")
        self.assertEqual(rep2b["summary"]["pe_judged_count"], 0)
        # 无该日外部快照 / 无本地快照
        self.assertFalse(self.svc.audit(["600519"], asof="2099-01-01")["ok"])
        self.lake.delete_data("valuation", "2026-11-26")
        self.assertFalse(self.svc.audit(["600519"])["ok"])

    def test_audit_missing_raw_pending(self):
        rep = self.svc.audit(["000001"])
        self.assertEqual(rep["records"][0]["status"], "pending")
        self.assertIn("收盘", rep["records"][0]["reason"])

    def test_dividend_yield_from_local_events_and_optional_hithink_audit(self):
        # 本地分红底稿：2026-06-26 每股 0.6（近 12 月内）；2025-11-01 的 0.4 在窗外
        div = DividendService(lake=self.lake)
        self.assertTrue(div.save_events("600519", pd.DataFrame([
            {"ex_date": "2025-11-01", "cash_div": 0.4, "stock_div": 0.0,
             "transfer_div": 0.0, "symbol": "600519", "source": "test",
             "fetched_at": "2026-12-18 10:00:00"},
            {"ex_date": "2026-06-26", "cash_div": 0.6, "stock_div": 0.0,
             "transfer_div": 0.0, "symbol": "600519", "source": "test",
             "fetched_at": "2026-12-18 10:00:00"},
        ]), source="cninfo_dividend", source_name="巨潮资讯"))
        vals = self.svc.latest_valuations(["600519"], record=True)
        r = vals["600519"]
        self.assertAlmostEqual(r["xilv"], 0.6 / 30.0 * 100.0)
        hist = self.svc.load_history("600519")
        self.assertAlmostEqual(float(hist["xilv"].iloc[-1]), 0.6 / 30.0 * 100.0)
        # 无底稿的标的不猜 0：保持 None
        self.assertIsNone(self.svc.calc_symbol("000001")["xilv"])

        class FakeHithink:
            def __init__(self, fail=False):
                self.fail = fail
                self.calls = 0

            def available(self):
                return True

            def fetch_valuation_snapshot(self, symbols):
                self.calls += 1
                if self.fail:
                    raise RuntimeError("同花顺限流")
                return {"600519": {"pe": 10.8, "pb": 3.75,
                                   "source": "hithink_api"}}

        fake = FakeHithink()
        svc = StockValuationService(lake=self.lake, now_fn=lambda: self.now,
                                    hithink_client=fake)
        rep = svc.audit(["600519"], asof="2026-12-17", benchmark="hithink")
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["benchmark"], "hithink")
        self.assertTrue(rep["pe_comparable"])
        rec = rep["records"][0]
        self.assertEqual(rec["status"], "validated")
        self.assertIsNotNone(rec["pe_rel"])      # TTM 基准下 PE 也参与判定
        self.assertIsNotNone(rec["pb_rel"])
        self.assertEqual(fake.calls, 1)
        self.assertEqual(rep["summary"]["benchmark"], "hithink")

        # auto：同花顺失败自动回退本地估值快照（常规路径不断档）
        bad = FakeHithink(fail=True)
        svc_bad = StockValuationService(lake=self.lake, now_fn=lambda: self.now,
                                        hithink_client=bad)
        auto = svc_bad.audit(["600519"], asof="2026-11-26", benchmark="auto")
        self.assertTrue(auto["ok"])
        self.assertEqual(auto["benchmark"], "local")
        self.assertIn("同花顺", auto.get("benchmark_fallback_error", ""))
        # 显式要求 hithink 失败 ⇒ 如实返回错误（不静默换源）
        hard = svc_bad.audit(["600519"], asof="2026-11-26", benchmark="hithink")
        self.assertFalse(hard["ok"])
        self.assertEqual(hard["benchmark"], "hithink")
        self.assertIn("同花顺", hard["error"])

    def test_index_service_watch_portfolio_self_calc(self):
        # 第二个标的有财报但净资产为负 & 亏损 → 组合聚合时应剔除
        bad = _reports("000001", net_assets_ps=-2.0, roe=None)
        for r in bad:
            r["eps"] = -abs(float(r["eps"]))
            r["name"] = "样本银行"
        good = _reports("600519")
        for rd in ("2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"):
            rows = [{**r, "source": "test", "fetched_at": "2026-10-25"}
                    for r in good if r["report_date"] == rd]
            rows += [{**r, "source": "test", "fetched_at": "2026-10-25"}
                     for r in bad if r["report_date"] == rd]
            self.assertTrue(self.lake.save_data("fin_report", rd, pd.DataFrame(rows)))
        raw2 = pd.DataFrame({
            "date": ["2026-12-17"], "open": [5.0], "high": [5.2],
            "low": [4.9], "close": [5.0], "volume": [100.0],
        })
        self.assertTrue(self.lake.save_data("kline_daily_raw", "000001", raw2))
        wl = WatchlistStore()
        wl.entries = [make_entry("600519", "贵州茅台"), make_entry("510300", "沪深300ETF")]
        wl.save()
        ps = PortfolioStore()
        ps.save(new_portfolio("自算组合", members=[
            {"symbol": "600519", "name": "贵州茅台", "weight": 40.0},
            {"symbol": "000001", "name": "样本银行", "weight": 60.0},
        ], cash=0.0))
        svc = IndexValuationService(lake=self.lake)
        watch = {r["code"]: r for r in svc.list_category("zx")}
        row = watch["600519"]
        self.assertEqual(row["valuation_source"], SELF_CALC_SOURCE)
        self.assertFalse(row["not_applicable"])
        self.assertAlmostEqual(row["pe"], 30.0 / 2.8)
        self.assertAlmostEqual(row["pb"], 30.0 / 8.0)
        self.assertAlmostEqual(row["roe"], 0.125)
        self.assertIsNone(row["pe_pct"])   # 自算历史仅 1 日
        self.assertEqual(row["update_time"], "2026-12-17")
        self.assertTrue(watch["510300"]["not_applicable"])
        self.assertEqual(watch["510300"]["pe"], None)
        combos = svc.list_category("zuhe")
        c1 = next(r for r in combos if r["name"] == "自算组合")
        self.assertEqual(c1["valuation_source"], SELF_CALC_SOURCE)
        self.assertFalse(c1["not_applicable"])
        self.assertAlmostEqual(c1["pe"], 30.0 / 2.8, places=6)
        self.assertAlmostEqual(c1["pb"], 30.0 / 8.0, places=6)
        self.assertAlmostEqual(c1["roe"], 0.125, places=6)
        self.assertEqual(c1["valuation_detail"]["pe_count"], 1)
        self.assertEqual(c1["valuation_detail"]["pb_count"], 1)
        # 自选/组合估值写入了自算历史分区
        self.assertTrue(self.lake.exists(ZONE_STOCK_VALUATION_SELF, "600519"))
        self.assertEqual(schema_for(ZONE_STOCK_VALUATION_SELF), STOCK_VALUATION_SELF)
        # 组合级自算历史（1 日）已落独立分区；分位不足 20 日保持 None
        pid = str(ps.list()[0].get("id"))
        pfile = portfolio_file_id(pid)
        self.assertTrue(self.lake.exists(ZONE_PORTFOLIO_VALUATION_SELF, pfile))
        phist = self.lake.load_data(ZONE_PORTFOLIO_VALUATION_SELF, pfile)
        self.assertEqual(list(phist.columns), list(PORTFOLIO_SELF_COLUMNS))
        self.assertEqual(len(phist), 1)
        self.assertEqual(c1["valuation_detail"]["history_n"], 1)
        self.assertIsNone(c1["pe_pct"])

    def test_portfolio_self_percentiles_after_20_days(self):
        # 构造 1 个成员组合；预置 19 日组合自算历史，调用 _portfolio_rows 后满 20 日 ⇒ 组合分位可用
        good = _reports("600519")
        for rd in ("2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"):
            rows = [{**r, "source": "test", "fetched_at": "2026-10-25"}
                    for r in good if r["report_date"] == rd]
            self.assertTrue(self.lake.save_data("fin_report", rd, pd.DataFrame(rows)))
        raw = pd.DataFrame({
            "date": ["2026-12-17"], "open": [30.0], "high": [30.0],
            "low": [30.0], "close": [30.0], "volume": [1000.0],
        })
        self.assertTrue(self.lake.save_data("kline_daily_raw", "600519", raw))
        ps = PortfolioStore()
        pf = new_portfolio("分位组合", members=[
            {"symbol": "600519", "name": "贵州茅台", "weight": 100.0},
        ], cash=0.0)
        ps.save(pf)
        pid = str(pf.get("id"))
        prior_days = [d.strftime("%Y-%m-%d")
                      for d in pd.bdate_range(end="2026-12-16", periods=19)]
        rows_hist = []
        for i, day in enumerate(prior_days):
            rows_hist.append({
                "date": day, "portfolio_id": pid,
                "pe": 10.0 + i * 0.01, "pb": 3.7 + i * 0.001,
                "xilv": None, "roe": 0.125,
                "components": 1, "pe_count": 1, "pb_count": 1,
                "roe_count": 1, "xilv_count": 0,
                "source": "self_calc", "fetched_at": "2026-12-16 10:00:00",
            })
        self.assertTrue(self.lake.save_data(
            ZONE_PORTFOLIO_VALUATION_SELF, portfolio_file_id(pid),
            pd.DataFrame(rows_hist)[list(PORTFOLIO_SELF_COLUMNS)]))
        svc = IndexValuationService(lake=self.lake)
        combos = svc.list_category("zuhe")
        c1 = next(r for r in combos if r["name"] == "分位组合")
        self.assertEqual(c1["valuation_detail"]["history_n"], 20)
        self.assertIsNotNone(c1["pe_pct"])
        self.assertIsNotNone(c1["pb_pct"])
        self.assertIsNone(c1["xilv_pct"])      # 无股息率不猜分位

    def test_script_helpers(self):
        self.assertEqual(quarter_ends("2026-09-30", 5),
                         ["2025-09-30", "2025-12-31", "2026-03-31",
                          "2026-06-30", "2026-09-30"])
        self.assertEqual(_clean_symbols(["sh600519", "510300", "000001", "bad", "600519"]),
                         ["600519", "000001"])
        calls = []

        class FakeSync:
            def refresh_fin_report(self, q):
                calls.append(q)
                return {"ok": True, "rows": 1, "message": "fake"}

        class FakeLake:
            def exists(self, zone, key):
                return key == "2025-12-31"

        res = backfill_fin_reports(["2025-12-31", "2026-03-31"],
                                   lake=FakeLake(), sync=FakeSync())
        self.assertEqual(calls, ["2026-03-31"])
        self.assertEqual(len(res), 2)
        self.assertTrue(res[0]["skipped"])
        self.assertTrue(res[1]["ok"])

        class FakeDivService:
            def __init__(self):
                self.calls = []

            def refresh_symbols(self, symbols, *, force=False, max_age_hours=24):
                self.calls.append((list(symbols), force))
                return {"targets": len(symbols), "counts": {"ok": 1}}

        fake_div = FakeDivService()
        out = backfill_dividends(["600519", "000001"], lake=FakeLake(),
                                 service=fake_div)
        self.assertEqual(out["targets"], 2)
        self.assertEqual(fake_div.calls, [(["600519", "000001"], False)])


if __name__ == "__main__":
    unittest.main()
