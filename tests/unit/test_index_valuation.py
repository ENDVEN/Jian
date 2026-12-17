"""指数估值 · 纯计算 / 注册表 / 快照 Provider / 服务（★2.43）。"""
from __future__ import annotations

import os
import tempfile
import unittest

import pandas as pd

from config import settings
from core.index_valuation import (
    BAND_LABELS, band_from_expensive_pct, color_anchor_for_sort, compute_ytd_return,
    default_sort_dir, default_sort_for_category, expensive_pct, filter_rows, fmt_dividend,
    fmt_num, fmt_pct, fmt_roe, fmt_ytd, main_metric, metric_cell_band, metric_expensive_pct,
    sort_rows, sort_value, valuation_band, weighted_ytd,
)
from data import index_registry
from data.index_valuation_feed import (
    normalize_snapshot_rows, rows_from_frame, snapshot_data_date, snapshot_frame,
)
from data.index_valuation_service import IndexValuationService, registry_totals
from data.market_db import get_lake
from data.portfolio_store import PortfolioStore, members_from_entries, new_portfolio
from data.watchlist_store import WatchlistStore, make_entry


def _fake_blocks(registry_rows=None):
    """由静态注册表构造 6 类假 API 回包（含不适用/陈旧/不足十年/缺失样本）。"""
    regs = registry_rows if registry_rows is not None else index_registry.all_indices()
    by_cat = {k: [] for k in index_registry.INDEX_CATEGORY_KEYS}
    for i, reg in enumerate(regs):
        code = reg["code"]
        not_applicable = code == "000832.CSI"
        raw = {
            "code": code, "name": reg["name"],
            "pe": 0 if not_applicable else round(10 + (i % 30), 2),
            "pe_pct": 0 if not_applicable else float((i * 7) % 100),
            "pb": 0 if not_applicable else round(1.0 + (i % 9) * 0.2, 2),
            "pb_pct": 0 if not_applicable else float((i * 11) % 100),
            "xilv": 0 if not_applicable else round(1.0 + (i % 5) * 0.5, 2),
            "xilv_pct": 0 if not_applicable else float((i * 13) % 100),
            "roe": None if not_applicable else round(0.05 + (i % 10) * 0.01, 4),
            "ytd": round(-20 + (i % 17) * 1.5, 2),
            "recommand": "pb" if code == "000811.CSI" else "",
            "insufficient": code == "HSTECH.HI",
            "start_date": "2020-07-27" if code == "HSTECH.HI" else "",
            "stale": code == "8841101.WI",
            "update_time": "2026-05-15" if code == "8841101.WI" else "2026-12-17",
            "not_applicable": not_applicable,
            "desc": "估值不适用" if not_applicable else "中性",
        }
        for key in reg["category_keys"]:
            if key in by_cat:
                by_cat[key].append(dict(raw))
    return [{"key": key, "rows": by_cat[key]} for key in index_registry.INDEX_CATEGORY_KEYS]


class _FakeProvider:
    def __init__(self, blocks=None, fail: bool = False):
        self.blocks = blocks if blocks is not None else _fake_blocks()
        self.fail = fail
        self.calls = 0

    def fetch_categories(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("模拟网络失败")
        return self.blocks


class TestRegistry(unittest.TestCase):
    def test_order_and_counts(self):
        self.assertEqual([k for k, _ in index_registry.CATEGORY_ORDER],
                         ["jx", "zx", "gm", "hy", "cl", "zt", "jw", "zuhe"])
        counts = index_registry.category_counts()
        self.assertEqual(len(index_registry.INDEX_ROWS), 190)
        self.assertEqual(counts["jx"], 13)
        self.assertEqual(counts["gm"], 27)
        self.assertEqual(counts["hy"], 94)
        self.assertEqual(counts["cl"], 23)
        self.assertEqual(counts["zt"], 31)
        self.assertEqual(counts["jw"], 13)
        totals = registry_totals()
        self.assertEqual(totals["unique"], 190)
        self.assertEqual(totals["slots"], 201)

    def test_recommand_copied_and_lookup(self):
        rec = index_registry.get_index("000811.CSI")
        self.assertEqual(rec["recommand"], "pb")
        self.assertIn("hy", rec["category_keys"])
        pb_count = sum(1 for r in index_registry.INDEX_ROWS if r[3] == "pb")
        self.assertEqual(pb_count, 30)
        self.assertIsNone(index_registry.get_index("NO_SUCH"))


class TestCoreBandsAndColors(unittest.TestCase):
    def _row(self, **kw):
        base = {
            "kind": "index", "code": "X", "name": "测试",
            "recommand": "", "not_applicable": False,
            "pe": 10.0, "pe_pct": 5.0, "pb": 2.0, "pb_pct": 45.0,
            "xilv": 2.0, "xilv_pct": 90.0, "roe": 0.12, "ytd": 1.0,
        }
        base.update(kw)
        return base

    def test_band_boundaries(self):
        cases = [
            (None, "na"), (0, "extlow"), (10, "extlow"), (10.01, "low"),
            (30, "low"), (30.01, "mid"), (70, "mid"), (70.01, "high"),
            (90, "high"), (90.01, "exthigh"), (100, "exthigh"),
        ]
        for pct, expected in cases:
            self.assertEqual(band_from_expensive_pct(pct), expected, pct)

    def test_main_metric_and_direction(self):
        self.assertEqual(main_metric(self._row()), "pe")
        self.assertEqual(main_metric(self._row(recommand="pb")), "pb")
        self.assertEqual(main_metric(self._row(recommand="xilv")), "xilv")
        # 股息率方向反向：xilv_pct=90 越便宜 ⇒ expensive=10
        self.assertAlmostEqual(expensive_pct(self._row(recommand="xilv")), 10.0)
        self.assertAlmostEqual(expensive_pct(self._row(recommand="pb")), 45.0)
        # 不适用/自选/组合
        self.assertEqual(valuation_band(self._row(not_applicable=True)), "na")
        self.assertEqual(valuation_band(self._row(kind="watch", not_applicable=True)), "watch")
        self.assertEqual(valuation_band(self._row(kind="portfolio", not_applicable=True)), "portfolio")
        self.assertEqual(valuation_band(self._row(recommand="pb")), "mid")
        self.assertEqual(valuation_band(self._row(recommand="pb", pb_pct=5.0)), "extlow")

    def test_dynamic_color_anchor_follows_sort_key(self):
        self.assertEqual(color_anchor_for_sort("pe_pct"), "pe_pct")
        self.assertEqual(color_anchor_for_sort("pe"), "pe_pct")
        self.assertEqual(color_anchor_for_sort("pb_pct"), "pb_pct")
        self.assertEqual(color_anchor_for_sort("pb"), "pb_pct")
        self.assertEqual(color_anchor_for_sort("xilv_pct"), "xilv_pct")
        self.assertEqual(color_anchor_for_sort("xilv"), "xilv_pct")
        self.assertIsNone(color_anchor_for_sort("roe"))
        self.assertIsNone(color_anchor_for_sort("ytd"))
        self.assertIsNone(color_anchor_for_sort("name"))

        row = self._row(pe_pct=5.0, pb_pct=80.0, xilv_pct=90.0)
        # 按 PE 排：只有 PE分位着色（极低）
        self.assertEqual(metric_cell_band(row, "pe_pct", "pe_pct"), "extlow")
        self.assertIsNone(metric_cell_band(row, "pb_pct", "pe_pct"))
        # 按 PB 排：PB分位 80 → 较高
        self.assertEqual(metric_cell_band(row, "pb_pct", "pb_pct"), "high")
        self.assertIsNone(metric_cell_band(row, "pe_pct", "pb_pct"))
        # 按股息率排：xilv_pct=90 越便宜 → 极低（方向反向）
        self.assertEqual(metric_cell_band(row, "xilv_pct", "xilv_pct"), "extlow")
        self.assertIsNone(metric_cell_band(row, "xilv_pct", None))
        # 不适用行永不着色
        self.assertIsNone(metric_cell_band(self._row(not_applicable=True), "pe_pct", "pe_pct"))

    def test_default_sort_direction_and_null_last(self):
        self.assertEqual(default_sort_for_category("jx"), ("pe_pct", True))
        self.assertEqual(default_sort_for_category("zuhe"), ("ytd", False))
        self.assertTrue(default_sort_dir("pe"))
        self.assertTrue(default_sort_dir("pb_pct"))
        self.assertFalse(default_sort_dir("xilv"))
        self.assertFalse(default_sort_dir("xilv_pct"))
        self.assertFalse(default_sort_dir("roe"))
        self.assertFalse(default_sort_dir("ytd"))

        rows = [
            self._row(code="a", pe_pct=50.0),
            self._row(code="b", pe_pct=None),
            self._row(code="c", pe_pct=10.0),
            self._row(code="d", pe_pct=None),
        ]
        asc = sort_rows(rows, "pe_pct", True)
        self.assertEqual([r["code"] for r in asc], ["c", "a", "b", "d"])
        desc = sort_rows(rows, "pe_pct", False)
        self.assertEqual([r["code"] for r in desc], ["a", "c", "b", "d"])
        # 不适用行不参与数值排序（排最后）
        na = self._row(code="na", not_applicable=True, pe=0)
        self.assertIsNone(sort_value(na, "pe"))
        self.assertIsNone(sort_value(na, "pe_pct"))
        # 自选/组合只有今年收益可排
        lazy = {"kind": "portfolio", "ytd": -3.5, "not_applicable": True}
        self.assertEqual(sort_value(lazy, "ytd"), -3.5)
        self.assertIsNone(sort_value(lazy, "pe"))

    def test_formatters(self):
        self.assertEqual(fmt_num(None), "—")
        self.assertEqual(fmt_num(12.345), "12.35")
        self.assertEqual(fmt_pct(2.6), "2.60%")
        self.assertEqual(fmt_dividend(1.6), "1.60%")
        self.assertEqual(fmt_roe(0.1425), "14.25%")
        self.assertEqual(fmt_ytd(None), ("—", "na"))
        self.assertEqual(fmt_ytd(1.23), ("+1.23%", "up"))
        self.assertEqual(fmt_ytd(-0.49), ("−0.49%", "down"))
        self.assertEqual(fmt_ytd(0.0), ("0.00%", "flat"))

    def test_filter_rows(self):
        rows = [self._row(name="恒生科技指数", code="HSTECH.HI"),
                self._row(name="沪深300", code="000300.SH")]
        self.assertEqual(len(filter_rows(rows, "恒生")), 1)
        self.assertEqual(len(filter_rows(rows, "000300")), 1)
        self.assertEqual(len(filter_rows(rows, "")), 2)
        self.assertEqual(len(filter_rows(rows, "不存在")), 0)

    def test_ytd_returns(self):
        dates = pd.to_datetime(["2025-12-30", "2025-12-31", "2026-06-30", "2026-12-17"])
        df = pd.DataFrame({"date": dates, "close": [100.0, 100.0, 110.0, 120.0]})
        self.assertAlmostEqual(compute_ytd_return(df), 20.0)
        # 只有今年数据（无去年末）⇒ None，不拿首日当期初
        only_this = df[df["date"] >= "2026-01-01"]
        self.assertIsNone(compute_ytd_return(only_this))
        self.assertIsNone(compute_ytd_return(pd.DataFrame()))
        # 加权：现金 0 收益也计入总权重
        self.assertAlmostEqual(weighted_ytd([(50, 10.0), (50, 0.0)]), 5.0)
        self.assertIsNone(weighted_ytd([(50, 10.0), (50, None)]))
        self.assertIsNone(weighted_ytd([]))


class TestFeedNormalize(unittest.TestCase):
    def test_normalize_flags_and_roundtrip(self):
        regs = [
            {"code": "000811.CSI", "name": "细分有色", "category_keys": ("hy",), "recommand": "pb"},
            {"code": "000832.CSI", "name": "中证转债", "category_keys": ("cl",), "recommand": ""},
            {"code": "000300.SH", "name": "沪深300", "category_keys": ("jx", "gm"), "recommand": ""},
        ]
        blocks = [{
            "key": "hy", "rows": [
                {"code": "000811.CSI", "pe": 11.28, "pe_pct": 0.49, "pb": 2.39,
                 "pb_pct": 43.3, "xilv": 2.32, "xilv_pct": 98.89, "roe": 0.214,
                 "ytd": -28.3, "recommand": "pb", "insufficient": False,
                 "start_date": "", "stale": False, "update_time": "2026-12-17",
                 "not_applicable": False, "desc": "极低"},
                {"code": "000832.CSI", "pe": 0, "pe_pct": 0, "pb": 0, "pb_pct": 0,
                 "xilv": 0, "xilv_pct": 0, "roe": None, "ytd": -13.67,
                 "recommand": "", "insufficient": False, "start_date": "",
                 "stale": False, "update_time": "2026-12-17",
                 "not_applicable": True, "desc": "估值不适用"},
            ],
        }]
        rows = normalize_snapshot_rows(blocks, regs, source="test",
                                       fetched_at="2026-12-17 18:00:00")
        self.assertEqual(len(rows), 3)
        r = rows[0]
        self.assertEqual(r["recommand"], "pb")
        self.assertAlmostEqual(r["pe"], 11.28)
        self.assertAlmostEqual(r["pb_pct"], 43.3)
        self.assertEqual(r["source"], "test")
        # 不适用行：0 占位不得进来；ytd 保留
        na = rows[1]
        self.assertTrue(na["not_applicable"])
        self.assertEqual(na["desc"], "估值不适用")
        for k in ("pe", "pe_pct", "pb", "pb_pct", "xilv", "xilv_pct", "roe"):
            self.assertIsNone(na[k], k)
        self.assertAlmostEqual(na["ytd"], -13.67)
        # 缺失 API 的指数：保留行，指标 None（不丢人不造假）
        miss = rows[2]
        self.assertIsNone(miss["pe"])
        self.assertIsNone(miss["pe_pct"])
        self.assertEqual(miss["category_keys"], ("jx", "gm"))

        # DataFrame 往返
        frame = snapshot_frame(rows)
        back = rows_from_frame(frame)
        self.assertEqual(len(back), 3)
        self.assertEqual(back[0]["category_keys"], ("hy",))
        self.assertAlmostEqual(back[0]["pe_pct"], 0.49)
        self.assertTrue(back[1]["not_applicable"])
        self.assertIsNone(back[1]["pe"])
        self.assertEqual(snapshot_data_date(back), "2026-12-17")


class TestService(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_idx_svc_")
        settings.USER_DATA_DIR = self._tmp.name
        self.provider = _FakeProvider()
        self.svc = IndexValuationService(provider=self.provider)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_empty_then_refresh_and_list(self):
        empty = self.svc.load_snapshot()
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["rows"], [])
        counts0 = self.svc.category_counts(empty)
        self.assertEqual(counts0["jx"], 13)
        self.assertEqual(counts0["hy"], 94)
        self.assertEqual(counts0["zx"], 0)
        self.assertEqual(counts0["zuhe"], 0)
        self.assertEqual(self.svc.list_category("jx", empty), [])

        snap = self.svc.refresh()
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["updated_at"], "2026-12-17")
        self.assertEqual(len(snap["rows"]), 190)
        self.assertEqual(self.provider.calls, 1)
        snap2 = self.svc.load_snapshot()
        self.assertTrue(snap2["ok"])
        self.assertEqual(len(snap2["rows"]), 190)

        jx = self.svc.list_category("jx", snap2)
        self.assertEqual(len(jx), 13)
        self.assertTrue(all(r["kind"] == "index" for r in jx))
        hy = self.svc.list_category("hy", snap2)
        self.assertEqual(len(hy), 94)
        r = next(x for x in hy if x["code"] == "000811.CSI")
        self.assertEqual(r["recommand"], "pb")
        cl = self.svc.list_category("cl", snap2)
        zz = next(x for x in cl if x["code"] == "000832.CSI")
        self.assertTrue(zz["not_applicable"])
        self.assertIsNone(zz["pe"])

    def test_refresh_failure_keeps_old_cache(self):
        self.svc.refresh()
        self.provider.fail = True
        with self.assertRaises(RuntimeError):
            self.svc.refresh()
        snap = self.svc.load_snapshot()
        self.assertTrue(snap["ok"])
        self.assertEqual(len(snap["rows"]), 190)

    def test_watch_and_portfolio_only_ytd(self):
        lake = get_lake()
        dates = pd.to_datetime(["2025-12-31", "2026-12-17"])
        for zone, sym, closes in (("etf_daily", "510300", [4.0, 4.4]),
                                   ("kline_daily", "600519", [100.0, 90.0])):
            df = pd.DataFrame({
                "date": dates, "open": closes, "high": closes, "low": closes,
                "close": closes, "volume": [1000.0, 1000.0],
            })
            self.assertTrue(lake.save_data(zone, sym, df))
        wl = WatchlistStore()
        wl.entries = [make_entry("510300", "沪深300ETF"), make_entry("600519", "贵州茅台")]
        wl.save()
        ps = PortfolioStore()
        ps.save(new_portfolio(
            "我的核心组合",
            members=members_from_entries([{"symbol": "510300", "name": "沪深300ETF"}],
                                         mode="equal")))
        ps.save(new_portfolio(
            "缺数据组合", members=members_from_entries([{"symbol": "999999", "name": "无数据"}])))

        self.svc.refresh()
        snap = self.svc.load_snapshot()
        counts = self.svc.category_counts(snap)
        self.assertEqual(counts["zx"], 2)
        self.assertEqual(counts["zuhe"], 2)

        watch = self.svc.list_category("zx", snap)
        self.assertEqual(len(watch), 2)
        self.assertTrue(all(r["kind"] == "watch" and r["not_applicable"] for r in watch))
        w510 = next(r for r in watch if r["code"] == "510300")
        self.assertAlmostEqual(w510["ytd"], 10.0, places=4)
        self.assertIsNone(w510["pe"])
        self.assertIsNone(w510["pe_pct"])

        combos = self.svc.list_category("zuhe", snap)
        self.assertEqual(len(combos), 2)
        c1 = next(r for r in combos if r["name"] == "我的核心组合")
        self.assertEqual(c1["kind"], "portfolio")
        self.assertEqual(c1["members"], 1)
        self.assertAlmostEqual(c1["ytd"], 10.0, places=4)
        self.assertIsNone(c1["pb"])
        c2 = next(r for r in combos if r["name"] == "缺数据组合")
        self.assertIsNone(c2["ytd"])   # 缺数据如实 None，不当 0


if __name__ == "__main__":
    unittest.main()
