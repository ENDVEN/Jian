"""成本跟踪数据服务 / 轮次覆盖存储单测（★2.53 / ETF-COST-TRACKING P2；离线合成数据）。"""
from __future__ import annotations

import os
import tempfile
import unittest

import pandas as pd

from config import settings
from data.etf_flow_cost_service import (
    BENCHMARK_CODE, BENCHMARK_NAME, cost_pool_signature, invalidate_cost_cache,
    load_cost_page_data, reset_round_boundaries, save_round_boundary_override,
    save_round_partition,
)
from data.etf_flow_store import (clear_round_overrides, load_round_overrides,
                                 save_pool)
from data.index_valuation_history import HISTORY_COLUMNS, ZONE_INDEX_VALUATION_HISTORY
from data.market_db import get_lake


class EtfFlowCostServiceTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_etf_cost_service_")
        settings.USER_DATA_DIR = self._tmp.name
        invalidate_cost_cache()
        self.lake = get_lake()
        pool = [
            {"symbol": "510300", "name": "沪深300ETF华泰柏瑞", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "510310", "name": "沪深300ETF易方达", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "512050", "name": "A500ETF华夏", "index": "中证A500",
             "group": "extended", "enabled": True},
        ]
        save_pool(pool)
        dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-10-01", periods=40)]
        for code, idx, base_sh, nav, amt in (
            ("510300", "沪深300", 100.0e8, 4.0, 50.0e8),
            ("510310", "沪深300", 50.0e8, 4.2, 20.0e8),
            ("512050", "中证A500", 80.0e8, 1.0, 10.0e8),
        ):
            shares = []
            cur = base_sh
            for i in range(len(dates)):
                if i > 0:
                    # 前 12 日持续净申购；中间小幅赎回后再流入
                    if i <= 12:
                        cur *= 1.004
                    elif i <= 16:
                        cur *= 0.997
                    elif i <= 26:
                        cur *= 1.003
                shares.append(cur)
            share_df = pd.DataFrame({
                "date": dates, "shares": shares, "nav": [nav] * len(dates),
                "nav_source": ["test"] * len(dates),
                "shares_source": ["sse"] * len(dates),
                "fetched_at": ["2026-12-17 20:00:00"] * len(dates),
            })
            assert self.lake.save_data("etf_share_daily", code, share_df)
            daily = pd.DataFrame({
                "date": dates, "open": [nav] * len(dates),
                "high": [nav] * len(dates), "low": [nav] * len(dates),
                "close": [nav] * len(dates), "volume": [1.0e8] * len(dates),
                "amount": [amt] * len(dates), "symbol": [code] * len(dates),
                "pct": [0.0] * len(dates),
            })
            assert self.lake.save_data("etf_daily", code, daily)
        # 为 沪深300 写一份指数历史 close（用于指数点口径，避免 fallback）
        idx_dates = dates
        idx_df = pd.DataFrame({
            "date": idx_dates,
            "pe": [12.0] * len(idx_dates), "pb": [1.3] * len(idx_dates),
            "xilv": [2.5] * len(idx_dates), "roe": [0.10] * len(idx_dates),
            "close": [4000.0 + i * 2.0 for i in range(len(idx_dates))],
            "source": ["test"] * len(idx_dates),
            "fetched_at": ["2026-12-17 20:00:00"] * len(idx_dates),
        })[list(HISTORY_COLUMNS)]
        assert self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY, "000300.SH", idx_df)
        bench_df = pd.DataFrame({
            "date": idx_dates,
            "pe": [16.0] * len(idx_dates), "pb": [1.5] * len(idx_dates),
            "xilv": [2.0] * len(idx_dates), "roe": [0.09] * len(idx_dates),
            "close": [5000.0 + i * 1.5 for i in range(len(idx_dates))],
            "source": ["test"] * len(idx_dates),
            "fetched_at": ["2026-12-17 20:00:00"] * len(idx_dates),
        })[list(HISTORY_COLUMNS)]
        assert self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY, BENCHMARK_CODE, bench_df)

    def tearDown(self):
        invalidate_cost_cache()
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_load_cost_data_and_cache(self):
        got = load_cost_page_data()
        self.assertTrue(got.get("ok"), got.get("reason"))
        self.assertEqual(got["data_date"], "2026-11-25")
        self.assertGreaterEqual(len(got["rounds"]), 1)
        self.assertIn("cost", got)
        cost = got["cost"]
        self.assertTrue(cost.get("ok"))
        self.assertIsNotNone(cost.get("net_inflow_yi"))
        self.assertIsNotNone(cost.get("cost_dev_nav"))
        self.assertIsNotNone(cost.get("cost_dev_vwap"))
        groups = {g["index_name"]: g for g in (cost.get("groups") or [])}
        self.assertIn("沪深300", groups)
        g = groups["沪深300"]
        self.assertEqual(g["members_total"], 2)
        self.assertGreaterEqual(g["members_active"], 1)
        self.assertEqual(g["point_source"], "index_history")
        self.assertIsNotNone(g["cost_nav_point"])
        self.assertIsNotNone(g["latest_point"])
        self.assertIsNotNone(g["cost_range_low"])
        self.assertIsNotNone(g["cost_range_high"])
        # 中证A500 无指数历史 → 成员净值归一化 fallback，且明确标注
        fb = groups.get("中证A500")
        self.assertIsNotNone(fb)
        self.assertEqual(fb["point_source"], "group_nav_fallback")
        self.assertIsNotNone(fb["cost_nav_point"])
        self.assertIn("conf_score", cost)
        self.assertIn("conf_factors", cost)
        etfs = cost.get("etfs") or []
        self.assertTrue(etfs)
        e0 = etfs[0]
        for key in ("cost_nav", "cost_vwap", "cost_nav_core", "cost_vwap_core",
                    "range_low", "range_high", "conf_score", "conf_label"):
            self.assertIn(key, e0)
        # 首次/无上一轮流出：应为 None，不填 0
        first = got["rounds"][0]
        self.assertIsNone(cost.get("previous_outflow_yi"))
        self.assertIsNone(cost.get("reflux_ratio"))
        # 中证全指基准叠加序列（本地指数估值历史 close，缺失不伪造）
        bench = got.get("benchmark") or {}
        self.assertEqual(bench.get("code"), BENCHMARK_CODE)
        self.assertEqual(bench.get("name"), BENCHMARK_NAME)
        self.assertEqual(bench.get("source"), "index_valuation_history")
        self.assertEqual(len(bench.get("series") or []), len(got.get("curve") or []))
        self.assertAlmostEqual(bench["series"][0]["close"], 5000.0)
        # 同签名缓存命中（同一对象）
        self.assertIs(load_cost_page_data(), got)
        # 历史回看：as_of 截断后数据日回退且不引用未来
        cut = load_cost_page_data(as_of_date="2026-11-10")
        self.assertTrue(cut.get("ok"))
        self.assertEqual(cut["data_date"], "2026-11-10")
        self.assertNotEqual(cut.get("pool_sig"), "")

    def test_round_overrides_save_apply_reset(self):
        base = load_cost_page_data()
        self.assertTrue(base.get("ok"))
        ridx = int(base["selected_index"])
        sel = base["selected_round"]
        # 把当前轮起点改到中段日期
        new_start = "2026-11-05"
        res = save_round_boundary_override(ridx, new_start, sel["end"])
        self.assertTrue(res.get("ok"), res)
        self.assertTrue(os.path.exists(
            os.path.join(settings.USER_DATA_DIR, "etf_flow_round_overrides.json")))
        got = load_cost_page_data()
        self.assertTrue(got.get("manual_override_active"))
        self.assertEqual(got["selected_round"]["start"], new_start)
        self.assertEqual(got["cost"].get("start"), new_start)
        # 覆盖只影响成本页，不改池配置
        from data.etf_flow_store import load_pool
        self.assertEqual(len(load_pool()), 3)
        self.assertEqual(load_round_overrides().get("pool_sig"),
                         cost_pool_signature())
        # 非法边界拒绝且不覆盖旧配置
        bad = save_round_boundary_override(ridx, "2026-11-20", "2026-11-01")
        self.assertFalse(bad.get("ok"))
        self.assertEqual(load_round_overrides().get("overrides")[0]["start"],
                         new_start)
        # 恢复自动
        self.assertTrue(reset_round_boundaries())
        self.assertTrue(clear_round_overrides())   # 不存在也幂等成功
        got2 = load_cost_page_data()
        self.assertFalse(got2.get("manual_override_active"))
        self.assertEqual(got2["selected_round"]["start"], sel["start"])


    def test_round_partition_save_apply_reset(self):
        base = load_cost_page_data()
        self.assertTrue(base.get("ok"))
        curve = base.get("curve") or []
        dates = [str(r.get("date") or "")[:10] for r in curve if r.get("date")]
        self.assertGreaterEqual(len(dates), 4)
        cut = dates[len(dates) // 2]
        partition = [
            {"start": dates[0], "end": cut},
            {"start": cut, "end": dates[-1]},
        ]
        res = save_round_partition(partition)
        self.assertTrue(res.get("ok"), res)
        self.assertEqual(load_round_overrides().get("version"), 2)
        got = load_cost_page_data()
        self.assertTrue(got.get("ok"), got.get("reason"))
        self.assertEqual(len(got["rounds"]), 2)
        self.assertTrue(got.get("manual_override_active"))
        self.assertTrue(got.get("manual_partition"))
        rounds = got["rounds"]
        self.assertEqual([r["index"] for r in rounds], [1, 2])
        self.assertTrue(rounds[0]["completed"])
        self.assertFalse(rounds[1]["completed"])
        self.assertEqual(rounds[1]["status"], "active")
        self.assertEqual(rounds[0]["manual"], True)
        self.assertEqual(rounds[1]["start"], cut)
        self.assertEqual(rounds[0]["end"], cut)
        cost = got["cost"]
        self.assertTrue(cost.get("ok"))
        self.assertIsNotNone(cost.get("conf_score"))
        self.assertIn("scale", cost.get("conf_factors") or {})
        # 自动分段列表仍保留供「恢复自动分段」预览
        self.assertGreaterEqual(len(got.get("auto_rounds") or []), 1)
        # 重叠分区被拒绝且不覆盖已有覆盖
        bad = save_round_partition([
            {"start": dates[0], "end": dates[-1]},
            {"start": dates[1], "end": dates[-1]},
        ])
        self.assertFalse(bad.get("ok"))
        self.assertEqual(len(load_round_overrides().get("rounds") or []), 2)
        # 恢复自动分段
        self.assertTrue(reset_round_boundaries())
        got2 = load_cost_page_data()
        self.assertFalse(got2.get("manual_override_active"))
        self.assertFalse(got2.get("manual_partition"))
        self.assertEqual(len(got2["rounds"]), len(base["rounds"]))


if __name__ == "__main__":
    unittest.main()
