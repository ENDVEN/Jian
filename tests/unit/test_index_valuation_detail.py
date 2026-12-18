"""指数详情 · 纯计算 / 数据服务 / 主列表分位对齐单测（★2.46）。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime

import pandas as pd

from config import settings
from core.index_valuation_detail import (
    MIN_HISTORY_POINTS, PERCENTILE_DIFF_LIMIT, align_percentile,
    align_row_percentiles, align_row_with_context, attach_risk_premium,
    band_stats, build_percentile_context, fmt_num, fmt_signed,
    header_payload, info_payload, join_bond_yield, metric_chart_payload,
    metric_meta, performance_payload, percentile_rank, prepare_history,
    quote_payload, slice_by_range, stage_payload, tone_of, valuation_band_for_pct,
)
from data.index_valuation_detail import (
    BOND_10Y_NAME, BOND_COLUMNS, FUNDS_GROUPS, ZONE_MACRO_ECO,
    IndexValuationDetailService, normalize_bond_yield, normalize_constituents,
    normalize_funds,
)
from data.index_valuation_feed import normalize_snapshot_rows, snapshot_frame
from data.index_valuation_history import (
    HISTORY_COLUMNS, ZONE_INDEX_VALUATION_HISTORY, append_snapshot_history,
    load_history,
)
from data.index_valuation_service import (
    SNAPSHOT_NAME, ZONE_INDEX_VALUATION, IndexValuationService,
)
from data.market_db import get_lake


def _history(n=300, start="2025-01-02", pb=None, pe=None, xilv=None, roe=None,
             close=None, yield_10y=None):
    dates = pd.bdate_range(start, periods=n)
    rows = []
    for i, d in enumerate(dates):
        rows.append({
            "date": d.strftime("%Y-%m-%d"),
            "pe": 10.0 + (i % 30) * 0.5 if pe is None else pe[i],
            "pb": 2.0 + (i % 20) * 0.05 if pb is None else pb[i],
            "xilv": 1.5 + (i % 10) * 0.1 if xilv is None else xilv[i],
            "roe": 0.08 + (i % 7) * 0.01 if roe is None else roe[i],
            "close": 1000.0 + i * 2 + (i % 17) * 5 if close is None else close[i],
            "yield_10y": 1.5 if yield_10y is None else yield_10y[i],
            "source": "测试源", "fetched_at": "2026-12-17 18:00:00",
        })
    return pd.DataFrame(rows)


class TestAlignmentAndHeader(unittest.TestCase):
    def test_align_percentile_normal_fallback_and_missing(self):
        hist = _history(100, start="2026-01-02", pb=[1.0 + i * 0.01 for i in range(100)])
        latest = 1.0 + 99 * 0.01
        # 正常重算：分位 100%，与快照 97% 差 3pp ≤ 5 ⇒ 用历史
        res = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=97.0,
                               as_of_date="2026-05-20")
        self.assertEqual(res["pct_source"], "history")
        self.assertAlmostEqual(res["pct"], 100.0, places=6)
        self.assertAlmostEqual(res["history_pct"], 100.0, places=6)
        # 超阈值：快照 80% 与历史 100% 差 20pp > 5 ⇒ 回退快照
        res2 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=80.0,
                                as_of_date="2026-05-20")
        self.assertEqual(res2["pct_source"], "snapshot_fallback")
        self.assertAlmostEqual(res2["pct"], 80.0)
        self.assertAlmostEqual(res2["history_pct"], 100.0, places=6)
        # 阈值可调
        res3 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=90.0,
                                as_of_date="2026-05-20", diff_limit=20.0)
        self.assertEqual(res3["pct_source"], "history")
        self.assertAlmostEqual(res3["pct"], 100.0, places=6)
        # 历史缺失 / 样本不足 ⇒ 回退快照
        self.assertEqual(align_percentile("pb", None, snapshot_value=2.0,
                                          snapshot_pct=44.0)["pct_source"], "snapshot")
        tiny = _history(MIN_HISTORY_POINTS - 1)
        self.assertEqual(align_percentile("pb", tiny, snapshot_value=2.0,
                                          snapshot_pct=44.0)["pct_source"], "snapshot")
        # 历史滞后于快照日期 ⇒ 回退快照
        res4 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=97.0,
                                as_of_date="2099-01-01")
        self.assertEqual(res4["pct_source"], "snapshot")
        self.assertAlmostEqual(res4["pct"], 97.0)
        # 快照分位缺失但历史可用 ⇒ 用历史；两者都无 ⇒ missing
        res5 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=None,
                                as_of_date="2026-05-20")
        self.assertEqual(res5["pct_source"], "history")
        self.assertEqual(align_percentile("pb", None, snapshot_value=None,
                                          snapshot_pct=None)["pct_source"], "missing")

    def test_align_percentile_3y_5y_window_recompute(self):
        # 前 3 年高位、后 3 年低位；3/5 年窗口与全窗口分位应不同且都按所选窗口重算
        n = 1560
        dates = pd.bdate_range("2020-01-02", periods=n)
        pb = [(20.0 + i * 0.001) if i < n // 2 else (5.0 + (i - n // 2) * 0.004)
              for i in range(n)]
        hist = pd.DataFrame({"date": [d.strftime("%Y-%m-%d") for d in dates],
                             "pb": pb, "pe": [10.0] * n, "xilv": [2.0] * n,
                             "roe": [0.1] * n, "close": [1000.0] * n})
        latest = pb[-1]
        r10 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=None,
                               range_key="10", as_of_date=dates[-1].strftime("%Y-%m-%d"))
        r5 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=None,
                              range_key="5", as_of_date=dates[-1].strftime("%Y-%m-%d"))
        r3 = align_percentile("pb", hist, snapshot_value=latest, snapshot_pct=None,
                              range_key="3", as_of_date=dates[-1].strftime("%Y-%m-%d"))
        self.assertEqual(r10["pct_source"], "history")
        self.assertEqual(r5["pct_source"], "history")
        self.assertEqual(r3["pct_source"], "history")
        s3 = slice_by_range(hist, "3")
        self.assertAlmostEqual(r3["pct"], percentile_rank(latest, s3["pb"].tolist()),
                               places=6)
        s5 = slice_by_range(hist, "5")
        self.assertAlmostEqual(r5["pct"], percentile_rank(latest, s5["pb"].tolist()),
                               places=6)
        self.assertNotAlmostEqual(r3["pct"], r10["pct"], places=2)
        self.assertLess(len(s3), len(s5))
        self.assertLess(len(s5), len(hist))

    def test_align_row_and_header_payload(self):
        hist = _history(80, start="2026-01-02",
                        pb=[1.0 + i * 0.02 for i in range(80)])
        row = {"kind": "index", "code": "000811.CSI", "name": "细分有色",
               "recommand": "pb", "pe": 11.0, "pe_pct": 99.0,
               "pb": 2.58, "pb_pct": 96.0, "xilv": 2.2, "xilv_pct": 50.0,
               "roe": 0.21, "update_time": "2026-04-30", "not_applicable": False}
        row["update_time"] = str(hist["date"].iloc[-1])
        out = align_row_percentiles(row, hist)
        self.assertAlmostEqual(out["pb_pct"], 100.0, places=6)
        self.assertEqual(out["pct_source"]["pb"], "history")
        self.assertEqual(out["pct_source"]["pe"], "snapshot_fallback")
        self.assertEqual(out["pct_source_main"], "history")
        self.assertAlmostEqual(out["pct_recalc"]["pb"], 100.0, places=6)
        self.assertEqual(out["pe_pct"], 99.0)   # 回退快照不改快照分位
        # 非指数 / 不适用不改
        lazy = align_row_percentiles({"kind": "watch", "code": "510300",
                                      "not_applicable": True}, hist)
        self.assertEqual(lazy["pct_source"], {})
        self.assertEqual(lazy["pct_source_main"], "")
        # 头卡：主指标 PB、等级中性、来源历史（1.8 在 80 个样本中排位 51.25%）
        hdr = header_payload({**row, "pb": 1.8, "pb_pct": 48.0}, hist,
                             range_key="10")
        self.assertEqual(hdr["main_metric"], "pb")
        self.assertEqual(hdr["recommand_label"], "荐PB")
        self.assertEqual(hdr["band"], "mid")
        self.assertEqual(hdr["level"], "中性")
        self.assertIn("细分有色", hdr["desc"])
        self.assertIn("估值等级：中性", hdr["desc"])
        self.assertIn("51.25%", hdr["desc"])
        self.assertEqual(hdr["pct_source"], "history")
        # 不适用
        na = header_payload({"kind": "index", "code": "X", "name": "转债",
                             "not_applicable": True}, hist)
        self.assertEqual(na["band"], "na")
        self.assertEqual(na["level"], "估值不适用")
        # 不足十年附注
        ins = header_payload({**row, "insufficient": True,
                              "start_date": "2020-07-27"}, hist)
        self.assertIn("不足 10 年", ins["note"])
        self.assertIn("2020-07-27", ins["note"])

    def test_context_alignment_matches_row_helper(self):
        hist = _history(100, start="2026-01-02",
                        pb=[1.0 + i * 0.01 for i in range(100)])
        row = {"kind": "index", "code": "000811.CSI", "name": "细分有色",
               "recommand": "pb", "pe": 11.0, "pe_pct": 99.0,
               "pb": 2.0, "pb_pct": 97.0, "xilv": 2.2, "xilv_pct": 50.0,
               "roe": 0.21, "update_time": str(hist["date"].iloc[-1]),
               "not_applicable": False}
        direct = align_row_percentiles(row, hist)
        ctx = build_percentile_context(hist)
        self.assertFalse(ctx["empty"])
        self.assertEqual(align_row_with_context(row, ctx), direct)
        # already_clean 快速路径（服务层使用）与完整清洗口径等价
        ctx_fast = build_percentile_context(prepare_history(hist),
                                            already_clean=True)
        self.assertEqual(align_row_with_context(row, ctx_fast), direct)
        # 空历史：与旧接口一致地回退快照
        ctx_empty = build_percentile_context(None)
        self.assertTrue(ctx_empty["empty"])
        out_empty = align_row_with_context(row, ctx_empty)
        self.assertEqual(out_empty["pb_pct"], 97.0)
        self.assertEqual(out_empty["pct_source"]["pb"], "snapshot")
        self.assertEqual(align_row_percentiles(row, None), out_empty)

    def test_band_helpers(self):
        self.assertEqual(valuation_band_for_pct("pe", 5.0), "extlow")
        self.assertEqual(valuation_band_for_pct("pb", 80.0), "high")
        self.assertEqual(valuation_band_for_pct("xilv", 95.0), "extlow")
        self.assertEqual(valuation_band_for_pct("xilv", 5.0), "exthigh")
        self.assertEqual(valuation_band_for_pct("pe", None), "na")
        self.assertEqual(tone_of(1.0), "positive")
        self.assertEqual(tone_of(-1.0), "negative")
        self.assertEqual(tone_of(0.0), "flat")
        self.assertEqual(tone_of(None), "flat")
        self.assertEqual(fmt_signed(12.3), "+12.30%")
        self.assertEqual(fmt_signed(-12.3), "−12.30%")
        self.assertEqual(fmt_signed(None), "—")
        self.assertEqual(fmt_num(None), "—")
        self.assertEqual(fmt_num(2.4162), "2.42")
        self.assertEqual(fmt_num(2.3, 2, "%"), "2.30%")
        st = band_stats([1, 2, 3, 4, 5])
        self.assertEqual(st["avg"], 3.0)
        self.assertIsNotNone(st["p10"])


class TestRiskPremiumAndPayloads(unittest.TestCase):
    def test_attach_and_join_risk_premium(self):
        df = pd.DataFrame({
            "date": ["2026-12-15", "2026-12-16", "2026-12-17"],
            "pe": [10.0, 0.0, 11.2896],
            "yield_10y": [2.0, 2.0, 1.4908],
        })
        out = attach_risk_premium(df)
        self.assertAlmostEqual(out["rp_diff"].iloc[0], 8.0)
        self.assertAlmostEqual(out["rp_ratio"].iloc[0], 5.0)
        self.assertTrue(pd.isna(out["rp_diff"].iloc[1]))
        self.assertAlmostEqual(out["rp_diff"].iloc[2], 100 / 11.2896 - 1.4908, places=4)
        self.assertAlmostEqual(out["rp_ratio"].iloc[2],
                               (100 / 11.2896) / 1.4908, places=4)
        # 按日期对齐（向后 7 天内可借）
        hist = pd.DataFrame({
            "date": ["2026-12-01", "2026-12-05", "2026-12-20"],
            "pe": [10.0, 10.0, 10.0], "pb": [1.0] * 3, "xilv": [1.0] * 3,
            "roe": [0.1] * 3, "close": [100.0] * 3,
        })
        y = pd.DataFrame({"date": ["2026-12-01", "2026-12-04"],
                          "yield_10y": [1.8, 1.9]})
        joined = join_bond_yield(hist, y)
        self.assertAlmostEqual(joined["yield_10y"].iloc[0], 1.8)
        self.assertAlmostEqual(joined["yield_10y"].iloc[1], 1.9)
        self.assertTrue(pd.isna(joined["yield_10y"].iloc[2]))   # 超 7 天不借
        # 无收益率列也不造数
        no_y = join_bond_yield(hist, None)
        self.assertTrue(no_y["rp_diff"].isna().all())

    def test_metric_chart_payload_directions_and_overlays(self):
        hist = _history(120, start="2026-03-02")
        p = metric_chart_payload(hist, "pb", "10")
        self.assertFalse(p["empty"])
        self.assertEqual(p["meta"]["label"], "市净率(PB)")
        self.assertEqual(p["range_n"], 120)
        self.assertIsNotNone(p["pct"])
        self.assertIsNotNone(p["p10"])
        self.assertIsNotNone(p["avg"])
        self.assertEqual(len(p["rows"]), 120)
        self.assertIsNone(p["rows"][0]["ma70"])
        self.assertIsNotNone(p["rows"][-1]["ma70"])
        # 股息率方向反向：分位 95 → 档位 extlow
        px = metric_chart_payload(hist, "xilv", "10")
        self.assertEqual(px["meta"]["direction"], "high")
        self.assertEqual(px["band"], valuation_band_for_pct("xilv", px["pct"]))
        # 风险溢价：差值与比值两口径
        pdiff = metric_chart_payload(hist, "rp", "10", "diff")
        pratio = metric_chart_payload(hist, "rp", "10", "ratio")
        self.assertEqual(pdiff["meta"]["suffix"], "%")
        self.assertEqual(pratio["meta"]["label"], "风险溢价(股债·比值)")
        self.assertEqual(pratio["meta"]["suffix"], "")
        last_pe = hist["pe"].iloc[-1]
        self.assertAlmostEqual(pdiff["latest"], 100 / last_pe - 1.5, places=4)
        self.assertAlmostEqual(pratio["latest"], (100 / last_pe) / 1.5, places=4)
        # ROE：换算百分数、不判贵贱但图表有档位
        pr = metric_chart_payload(hist, "roe", "10")
        self.assertAlmostEqual(pr["latest"], (0.08 + ((120 - 1) % 7) * 0.01) * 100,
                               places=4)
        self.assertEqual(pr["meta"]["suffix"], "%")
        self.assertFalse(pr["meta"]["has_cheap"])
        # 3 年窗口
        p3 = metric_chart_payload(hist, "pb", "3")
        self.assertLessEqual(p3["range_n"], p["range_n"])
        # 空历史
        empty = metric_chart_payload(None, "pb")
        self.assertTrue(empty["empty"])
        self.assertEqual(empty["rows"], [])
        self.assertEqual(metric_meta("rp", "ratio")["label"], "风险溢价(股债·比值)")

    def test_quote_payload(self):
        closes = [100.0 + i for i in range(300)]
        hist = _history(300, start="2025-06-02",
                        close=[100.0 + i * 0.5 for i in range(300)])
        q = quote_payload(hist, "1y")
        self.assertTrue(q["ok"])
        self.assertEqual(q["latest_date"], hist["date"].iloc[-1])
        self.assertAlmostEqual(q["latest_close"], 100.0 + 299 * 0.5)
        self.assertAlmostEqual(q["prev_close"], 100.0 + 298 * 0.5)
        self.assertAlmostEqual(q["change"], 0.5, places=6)
        self.assertAlmostEqual(q["change_pct"], 0.5 / (100.0 + 298 * 0.5) * 100,
                               places=6)
        self.assertEqual(len(q["series"]), q["range_n"])
        self.assertLessEqual(q["range_n"], 300)
        q3 = quote_payload(hist, "3y")
        self.assertGreaterEqual(q3["range_n"], q["range_n"])
        self.assertFalse(quote_payload(None, "1y")["ok"])
        _ = closes

    def test_performance_payload_ytd_and_drawdown(self):
        dates = ["2025-12-30", "2025-12-31", "2026-01-05", "2026-01-06", "2026-01-07"]
        closes = [100.0, 110.0, 121.0, 99.0, 110.0]
        hist = pd.DataFrame({
            "date": dates, "close": closes, "pe": [10.0] * 5, "pb": [1.0] * 5,
            "xilv": [1.0] * 5, "roe": [0.1] * 5,
        })
        p = performance_payload(hist, "ytd")
        self.assertTrue(p["ok"])
        self.assertEqual(p["start_date"], "2025-12-31")   # 区间前一日为基期
        self.assertEqual(p["end_date"], "2026-01-07")
        self.assertAlmostEqual(p["return_pct"], 0.0, places=6)   # 110/110-1
        self.assertAlmostEqual(p["max_drawdown"], (99.0 / 121.0 - 1) * 100, places=6)
        self.assertEqual(p["n_days"], 3)
        self.assertEqual(len(p["series"]), 4)
        self.assertAlmostEqual(p["series"][0]["net"], 100.0)
        self.assertAlmostEqual(p["series"][1]["net"], 110.0)
        # 近1月：区间起点较近，基期也随之后移
        p1m = performance_payload(hist, "1m")
        self.assertTrue(p1m["ok"])
        self.assertEqual(p1m["range_key"], "1m")
        self.assertFalse(performance_payload(None, "ytd")["ok"])

    def test_stage_payload_stage_and_periods(self):
        n = 300
        closes = [100.0 + i for i in range(n)]
        hist = _history(n, start="2025-01-02",
                        close=closes)
        rows = stage_payload(hist, "stage")
        self.assertEqual(len(rows), 12)
        labels = [r["label"] for r in rows]
        self.assertEqual(labels[:5], ["近1周", "近1月", "近3月", "近6月", "近1年"])
        self.assertEqual(labels[-2:], ["今年来", "成立来"])
        # 近1周：5 个交易日，基期为前一日
        last = closes[-1]
        base = closes[-6]
        self.assertAlmostEqual(rows[0]["pct"], (last / base - 1) * 100, places=6)
        self.assertEqual(rows[0]["up"], 5)
        self.assertEqual(rows[0]["down"], 0)
        # 月度/季度/年度：倒序分组
        months = stage_payload(hist, "month")
        self.assertGreater(len(months), 1)
        self.assertGreater(months[0]["label"], months[1]["label"])
        self.assertRegex(months[0]["label"], r"^\d{4}-\d{2}$")
        quarters = stage_payload(hist, "quarter")
        self.assertRegex(quarters[0]["label"], r"^\d{4}Q[1-4]$")
        years = stage_payload(hist, "year")
        self.assertRegex(years[0]["label"], r"^\d{4}$")
        self.assertEqual(stage_payload(None, "stage"), [])

    def test_info_payload(self):
        hist = _history(120, start="2026-03-02")
        items = info_payload(hist, {"recommand": "pb"})
        self.assertEqual([x["key"] for x in items],
                         ["pe", "pb", "xilv", "rp", "roe", "close"])
        by_key = {x["key"]: x for x in items}
        self.assertIsNone(by_key["close"]["pct"])
        self.assertEqual(by_key["close"]["pct_style"], "na")
        self.assertIsNotNone(by_key["close"]["avg"])
        self.assertIsNotNone(by_key["close"]["latest"])
        self.assertEqual(by_key["roe"]["pct_style"], "neutral")
        self.assertEqual(by_key["roe"]["band"], "neutral")
        self.assertIn("当前主指标（荐PB）", by_key["pb"]["hint"])
        for key in ("pe", "pb", "xilv", "rp"):
            self.assertIsNotNone(by_key[key]["pct"])
            self.assertEqual(by_key[key]["band"],
                             valuation_band_for_pct(key, by_key[key]["pct"]))
        # 无收益率：风险溢价为空但不填 0
        no_y = hist.drop(columns=["yield_10y"])
        items2 = info_payload(no_y, {"recommand": ""})
        rp = {x["key"]: x for x in items2}["rp"]
        self.assertIsNone(rp["latest"])
        self.assertIsNone(rp["pct"])
        self.assertNotIn("当前主指标", {x["key"]: x for x in items2}["pb"]["hint"])


class _FakeProvider:
    def __init__(self, fail_history=False, fail_constituents=False):
        self.fail_history = fail_history
        self.fail_constituents = fail_constituents
        self.history_calls = []
        self.constituent_calls = 0

    def fetch_history(self, code, metric="pe", years=10):
        self.history_calls.append((code, metric, years))
        if self.fail_history:
            raise RuntimeError("history down")
        n = 40
        dates = pd.bdate_range(end="2026-12-17", periods=n)
        base = {"pe": 11.0, "pb": 2.4, "xilv": 2.3, "roe": 21.4}[metric]
        return [{"date": d.strftime("%Y-%m-%d"), "value": base * (1 + i * 0.01),
                 "close": 8000.0 + i * 10} for i, d in enumerate(dates)]

    def fetch_constituents(self, code):
        self.constituent_calls += 1
        if self.fail_constituents:
            raise RuntimeError("constituents down")
        return _raw_constituents()


class _FundsProvider(_FakeProvider):
    def __init__(self, fail_funds=False, **kw):
        super().__init__(**kw)
        self.fail_funds = fail_funds
        self.funds_calls = 0

    def fetch_funds(self, code):
        self.funds_calls += 1
        if self.fail_funds:
            raise RuntimeError("funds down")
        return _raw_funds()


def _raw_funds():
    return {
        "sum": 4,
        "hot": {"titles": [], "list": [
            {"fund_code": "516650", "fund_name": "华夏细分有色ETF",
             "gm": "87.61亿", "main_code": "516650", "zf": -0.49},
            {"fund_code": "016707", "fund_name": "华夏联接A",
             "gm": "11.58亿", "main_code": "016707", "zf": -0.45},
        ]},
        "all": {"titles": [], "list": [
            {"fund_code": "016708", "fund_name": "华夏联接C",
             "gm": "48.46亿", "main_code": "016707", "zf": -0.45},
            {"fund_code": "516650", "fund_name": "华夏细分有色ETF",
             "gm": "87.61亿", "main_code": "516650", "zf": -0.49},
            {"fund_code": "159652", "fund_name": "汇添富有色ETF",
             "gm": "25.62亿", "main_code": "159652", "zf": "--"},
        ]},
        "etf": {"titles": [], "list": [
            {"fund_code": "516650", "fund_name": "华夏细分有色ETF",
             "gm": "87.61亿", "main_code": "516650", "zf": -0.49},
            {"fund_code": "159652", "fund_name": "汇添富有色ETF",
             "gm": "25.62亿", "main_code": "159652", "zf": "--"},
        ]},
        "cw_fund": {"titles": [], "list": [
            {"fund_code": "016708", "fund_name": "华夏联接C",
             "gm": "48.46亿", "main_code": "016707", "zf": -0.45},
            {"fund_code": "016707", "fund_name": "华夏联接A",
             "gm": "11.58亿", "main_code": "016707", "zf": -0.45},
        ]},
    }


def _raw_constituents():
    return {
        "code": "000811.CSI", "has_data": True,
        "gp": {"list": [
            {"code": "600111.SH", "name": "北方稀土", "perect": "5.02",
             "price": "33.18", "zdf": "-0.57", "sw_category": "有色金属",
             "scale": "1199亿"},
            {"code": "601899.SH", "name": "紫金矿业", "perect": "18.19",
             "price": "25.25", "zdf": "2.43", "sw_category": "有色金属",
             "scale": "6715亿"},
        ]},
        "hy": {"sw_category": {"series": [
            {"name": "有色金属", "data": 97.38, "data1": "97.38%"},
            {"name": "钢铁", "data": 0.70, "data1": "0.70%"},
        ]}},
    }


class TestDetailDataLayer(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_idx_detail_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()
        self.now = datetime(2026, 12, 17, 18, 0, 0)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def _bond_fetcher(self):
        raw = pd.DataFrame({
            "日期": ["2026-12-17", "2026-12-16", "bad-date"],
            "中国国债收益率2年": [1.0, 1.0, 1.0],
            "中国国债收益率10年": [1.49, 1.50, 1.51],
        })
        return normalize_bond_yield(raw, fetched_at="2026-12-17 18:00:00")

    def test_normalize_constituents_and_bond_yield(self):
        data = normalize_constituents(_raw_constituents(), code="000811.CSI",
                                      fetched_at="2026-12-17 18:00:00")
        self.assertTrue(data["ok"])
        self.assertEqual([s["code"] for s in data["stocks"]],
                         ["601899.SH", "600111.SH"])   # 按占比降序
        self.assertAlmostEqual(data["stocks"][0]["weight_pct"], 18.19)
        self.assertAlmostEqual(data["stocks"][1]["change_pct"], -0.57)
        self.assertEqual(data["industries"][0]["name"], "有色金属")
        # 多行业体系：申万/中证/Wind 分别保留；旧数据缺省时只回落到 sw
        self.assertEqual(set(data["industries_by_system"]), {"sw", "zz", "wind"})
        self.assertEqual(data["industries_by_system"]["sw"], data["industries"])
        self.assertEqual(data["industries_by_system"]["zz"], [])
        self.assertEqual(data["industries_by_system"]["wind"], [])
        self.assertAlmostEqual(data["industries"][0]["weight_pct"], 97.38)
        # 行业序列缺失时按成分股权重聚合
        raw2 = _raw_constituents()
        raw2["hy"] = {}
        data2 = normalize_constituents(raw2, code="000811.CSI")
        self.assertEqual(len(data2["industries"]), 1)
        self.assertAlmostEqual(data2["industries"][0]["weight_pct"], 23.21, places=2)
        self.assertFalse(normalize_constituents(None)["ok"])
        self.assertEqual(normalize_constituents(None)["stocks"], [])

        y = normalize_bond_yield(pd.DataFrame({
            "日期": ["2026-12-17", "2026-12-16", "bad"],
            "中国国债收益率10年": [1.49, None, 1.5],
        }), fetched_at="2026-12-17 18:00:00")
        self.assertEqual(list(y.columns), BOND_COLUMNS)
        self.assertEqual(list(y["date"]), ["2026-12-17"])
        self.assertAlmostEqual(y["yield_10y"].iloc[0], 1.49)
        self.assertEqual(y["source"].iloc[0], "akshare bond_zh_us_rate")

    def test_refresh_detail_fetch_backfill_bond_constituents_and_cache(self):
        provider = _FakeProvider()
        svc = IndexValuationDetailService(lake=self.lake, provider=provider,
                                          bond_fetcher=self._bond_fetcher,
                                          now_fn=lambda: self.now)
        self.assertTrue(svc.needs_refresh("000811.CSI")["history"])
        res = svc.refresh_detail("000811.CSI")
        self.assertTrue(res["history_ok"])
        self.assertTrue(res["history_fetched"])
        self.assertTrue(res["bond_fetched"])
        self.assertTrue(res["constituents_fetched"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(len(provider.history_calls), 4)
        self.assertEqual(provider.constituent_calls, 1)
        hist = load_history(self.lake, "000811.CSI")
        self.assertEqual(len(hist), 40)
        self.assertTrue(hist["close"].notna().all())
        # 10Y 缓存落盘 + 风险溢价可算
        bond = self.lake.load_data(ZONE_MACRO_ECO, BOND_10Y_NAME)
        self.assertEqual(len(bond), 2)
        enriched = svc.load_history("000811.CSI")
        self.assertIn("yield_10y", enriched.columns)
        self.assertIn("rp_diff", enriched.columns)
        self.assertTrue(enriched["rp_diff"].notna().any())
        # 成分股 JSON 缓存
        cached = svc.load_constituents("000811.CSI")
        self.assertTrue(cached["ok"])
        self.assertEqual(len(cached["stocks"]), 2)
        path = svc._constituents_path("000811.CSI")
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["code"], "000811.CSI")
        # 再次刷新：均在有效期内，不重复抓取
        res2 = svc.refresh_detail("000811.CSI")
        self.assertFalse(res2["history_fetched"])
        self.assertFalse(res2["bond_fetched"])
        self.assertFalse(res2["constituents_fetched"])
        self.assertEqual(len(provider.history_calls), 4)
        self.assertEqual(provider.constituent_calls, 1)

    def test_refresh_detail_failure_keeps_local_and_records_errors(self):
        provider = _FakeProvider(fail_history=True, fail_constituents=True)

        def bad_bond():
            raise RuntimeError("bond down")

        svc = IndexValuationDetailService(lake=self.lake, provider=provider,
                                          bond_fetcher=bad_bond,
                                          now_fn=lambda: self.now)
        # 同步读缓存绝不联网（缓存缺失 ⇒ 空结构）
        empty = svc.load_constituents("000811.CSI", refresh=False)
        self.assertFalse(empty["ok"])
        self.assertEqual(provider.constituent_calls, 0)
        res = svc.refresh_detail("000811.CSI")
        self.assertFalse(res["history_ok"])
        self.assertFalse(res["bond_fetched"])
        self.assertFalse(res["constituents_fetched"])
        joined = "；".join(res["errors"])
        self.assertIn("历史", joined)
        self.assertIn("10Y", joined)
        self.assertIn("成分股", joined)
        # 失败后退避：再次调用不立刻重试
        n_calls = len(provider.history_calls)
        res2 = svc.refresh_detail("000811.CSI")
        self.assertEqual(len(provider.history_calls), n_calls)
        self.assertFalse(res2["constituents_fetched"])

    def test_normalize_funds_and_cache_fetch(self):
        data = normalize_funds(_raw_funds(), code="000811.CSI",
                               fetched_at="2026-12-17 18:00:00")
        self.assertTrue(data["ok"])
        self.assertEqual(set(data["groups"]), set(FUNDS_GROUPS))
        self.assertEqual(data["count"], 4)
        # 排序按近1月收益率降序（缺值放最后）
        self.assertEqual([r["fund_code"] for r in data["groups"]["all"]],
                         ["016708", "516650", "159652"])
        self.assertIsNone(data["groups"]["all"][-1]["zf"])
        # 场内判定：etf 组为场内；hot/all 中命中 etf 代码为场内；场外组不提供双击操作
        by_code = {r["fund_code"]: r for r in data["groups"]["all"]}
        self.assertTrue(by_code["516650"]["exchange"])
        self.assertFalse(by_code["016708"]["exchange"])
        self.assertEqual(by_code["016708"]["main_code"], "016707")
        self.assertTrue(all(not r["exchange"] for r in data["groups"]["cw_fund"]))
        self.assertFalse(data["groups"]["cw_fund"][0]["exchange"])
        # 缓存读写 + 后台按需抓取（同步读不联网）
        provider = _FundsProvider()
        svc = IndexValuationDetailService(lake=self.lake, provider=provider,
                                          bond_fetcher=self._bond_fetcher,
                                          now_fn=lambda: self.now)
        empty = svc.load_funds("000811.CSI")
        self.assertFalse(empty["ok"])
        self.assertEqual(provider.funds_calls, 0)
        self.assertTrue(svc.needs_refresh("000811.CSI")["funds"])
        res = svc.refresh_detail("000811.CSI")
        self.assertTrue(res["funds_fetched"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(provider.funds_calls, 1)
        self.assertTrue(os.path.exists(svc._funds_path("000811.CSI")))
        cached = svc.load_funds("000811.CSI")
        self.assertTrue(cached["ok"])
        self.assertEqual(cached["count"], 4)
        self.assertEqual(provider.funds_calls, 1)
        # 缓存有效期内不重复抓取
        res2 = svc.refresh_detail("000811.CSI")
        self.assertFalse(res2["funds_fetched"])
        self.assertEqual(provider.funds_calls, 1)
        # 不支持关联基金的 provider：needs_refresh.funds=False，且刷新不报错
        svc2 = IndexValuationDetailService(lake=self.lake, provider=_FakeProvider(),
                                           bond_fetcher=self._bond_fetcher,
                                           now_fn=lambda: self.now)
        self.assertFalse(svc2.needs_refresh("000811.CSI")["funds"])

    def test_service_load_history_merges_bond(self):
        provider = _FakeProvider()
        svc = IndexValuationDetailService(lake=self.lake, provider=provider,
                                          bond_fetcher=self._bond_fetcher,
                                          now_fn=lambda: self.now)
        svc.refresh_detail("000811.CSI")
        df = svc.load_history("000811.CSI")
        last = df.iloc[-1]
        self.assertAlmostEqual(last["yield_10y"], 1.49)
        self.assertAlmostEqual(last["rp_diff"], 100 / last["pe"] - 1.49, places=4)
        self.assertAlmostEqual(last["rp_ratio"], (100 / last["pe"]) / 1.49, places=4)

    def test_main_list_percentile_alignment_and_fallback(self):
        # 快照 1 行（000811.CSI），历史 60 行
        code = "000811.CSI"
        row = {
            "code": code, "name": "细分有色", "kind": "index",
            "category_keys": ("hy",), "recommand": "pb",
            "pe": 11.0, "pe_pct": 99.0, "pb": 2.0, "pb_pct": 52.0,
            "xilv": 2.0, "xilv_pct": 30.0, "roe": 0.2, "ytd": 1.0,
            "insufficient": False, "start_date": "", "stale": False,
            "update_time": "2026-12-17", "not_applicable": False,
            "desc": "中性", "source": "测试源", "fetched_at": "2026-12-17 18:00:00",
        }
        self.assertTrue(self.lake.save_data(
            ZONE_INDEX_VALUATION, SNAPSHOT_NAME, snapshot_frame([row])))
        n = 60
        dates = pd.bdate_range(end="2026-12-17", periods=n)
        # pb：最新值 2.0 在 1.0..2.98 中排位约 50%（历史分位与快照 52 差 <5）
        pb = [1.0 + i * (1.98 / (n - 1)) for i in range(n)]
        hist = pd.DataFrame({
            "date": [d.strftime("%Y-%m-%d") for d in dates],
            "pe": [11.0] * n, "pb": pb,
            "xilv": [1.0 + (i % 10) * 0.2 for i in range(n)],
            "roe": [0.2] * n, "close": [8000.0] * n,
            "source": "测试源", "fetched_at": "2026-12-17 18:00:00",
        })
        df_hist = hist[HISTORY_COLUMNS] if "source" in HISTORY_COLUMNS else hist
        self.assertTrue(self.lake.save_data(
            ZONE_INDEX_VALUATION_HISTORY, code, df_hist))
        svc = IndexValuationService(lake=self.lake)
        rows = svc.list_category("hy", svc.load_snapshot())
        out = next(r for r in rows if r["code"] == code)
        expected_pb = percentile_rank(2.0, pb)
        self.assertAlmostEqual(expected_pb, 50.0, delta=1.0)
        self.assertAlmostEqual(out["pb_pct"], expected_pb, places=6)
        self.assertEqual(out["pct_source"]["pb"], "history")
        self.assertEqual(out["pct_source_main"], "history")
        # pe 快照 99% 与历史 100%（全部相同值）差 1pp? 相同值都 ≤ → 100，差 1 <5 → history
        self.assertEqual(out["pct_source"]["pe"], "history")
        # 历史缺失 ⇒ 全部回退快照
        self.lake.delete_data(ZONE_INDEX_VALUATION_HISTORY, code)
        svc2 = IndexValuationService(lake=self.lake)
        rows2 = svc2.list_category("hy", svc2.load_snapshot())
        out2 = next(r for r in rows2 if r["code"] == code)
        self.assertAlmostEqual(out2["pb_pct"], 52.0)
        self.assertEqual(out2["pct_source"]["pb"], "snapshot")
        self.assertEqual(out2["pct_source_main"], "snapshot")

    def test_percentile_diff_limit_constant(self):
        self.assertGreater(PERCENTILE_DIFF_LIMIT, 0)

    def test_clean_frame_date_validation_and_dedupe(self):
        from data.index_valuation_history import _clean_frame
        df = pd.DataFrame([
            {"date": "2026-12-17", "pe": 11.0, "pb": 2.0, "xilv": 2.0,
             "roe": 0.2, "close": 8000.0},
            {"date": "bad-date", "pe": 12.0, "pb": 2.1, "xilv": 2.0,
             "roe": 0.2, "close": 8001.0},
            {"date": "2026-02-30", "pe": 13.0, "pb": 2.2, "xilv": 2.0,
             "roe": 0.2, "close": 8002.0},
            {"date": " 2026-12-16 ", "pe": 10.5, "pb": 1.9, "xilv": 2.0,
             "roe": 0.2, "close": 7999.0},
        ])
        out = _clean_frame(df)
        self.assertEqual(list(out["date"]), ["2026-12-16", "2026-12-17"])
        self.assertAlmostEqual(float(out["pe"].iloc[0]), 10.5)
        self.assertAlmostEqual(float(out["pb"].iloc[1]), 2.0)

    def test_append_snapshot_history_preserves_close(self):
        from data.index_valuation_history import ZONE_INDEX_VALUATION_HISTORY
        seed = pd.DataFrame([{
            "date": "2026-12-17", "pe": 11.0, "pb": 2.0, "xilv": 2.0,
            "roe": 0.2, "close": 8000.0, "source": "历史底稿",
            "fetched_at": "2026-12-17 17:00:00",
        }], columns=HISTORY_COLUMNS)
        self.assertTrue(self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY,
                                            "000811.CSI", seed))
        row = {"kind": "index", "code": "000811.CSI", "pe": 11.0, "pb": 2.0,
               "xilv": 2.0, "roe": 0.2, "close": None, "update_time": "2026-12-17",
               "source": "快照", "not_applicable": False}
        res = append_snapshot_history(self.lake, [row],
                                      fetched_at="2026-12-17 18:00:00")
        self.assertEqual(res["skipped"], 1)
        hist = load_history(self.lake, "000811.CSI")
        self.assertAlmostEqual(float(hist["close"].iloc[0]), 8000.0)
        # 数值变化时更新当日行，但仍保留历史底稿 close
        row2 = dict(row, pe=12.0)
        res2 = append_snapshot_history(self.lake, [row2],
                                       fetched_at="2026-12-17 18:05:00")
        self.assertEqual(res2["rows_updated"], 1)
        hist2 = load_history(self.lake, "000811.CSI")
        self.assertAlmostEqual(float(hist2["close"].iloc[0]), 8000.0)
        self.assertAlmostEqual(float(hist2["pe"].iloc[0]), 12.0)


if __name__ == "__main__":
    unittest.main()
