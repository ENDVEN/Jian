"""组合自算估值历史与分位单测（★2.52 / INDEX-VALUATION S3 收尾）。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime

import pandas as pd

from config import settings
from data.lake_schema import PORTFOLIO_VALUATION_SELF, SCHEMA, schema_for
from data.market_db import get_lake
from data.pack_registry import asset_for, packable_assets
from data.portfolio_valuation_self import (
    PORTFOLIO_SELF_COLUMNS, ZONE_PORTFOLIO_VALUATION_SELF,
    PortfolioValuationSelfService, portfolio_file_id,
)


class TestPortfolioValuationSelf(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_pf_self_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()
        self.now = datetime(2026, 12, 18, 10, 0, 0)
        self.svc = PortfolioValuationSelfService(lake=self.lake,
                                                 now_fn=lambda: self.now)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old_dir
        self._tmp.cleanup()

    def test_zone_schema_and_record_idempotent(self):
        self.assertIn(ZONE_PORTFOLIO_VALUATION_SELF, SCHEMA)
        self.assertEqual(schema_for(ZONE_PORTFOLIO_VALUATION_SELF),
                         PORTFOLIO_VALUATION_SELF)
        self.assertIn("portfolio_valuation_self", packable_assets())
        self.assertEqual(asset_for("portfolio_valuation_self").category, "local_backup")
        agg = {"pe": 10.0, "pb": 2.0, "roe": 0.12, "xilv": 2.5,
               "components": 3, "pe_count": 2, "pb_count": 3,
               "roe_count": 3, "xilv_count": 2}
        self.assertEqual(self.svc.record_snapshot("pf1", "2026-12-17", agg), "added")
        self.assertEqual(self.svc.record_snapshot("pf1", "2026-12-17", agg), "skipped")
        hist = self.svc.load_history("pf1")
        self.assertEqual(list(hist.columns), list(PORTFOLIO_SELF_COLUMNS))
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist.iloc[0]["portfolio_id"], "pf1")
        self.assertEqual(hist.iloc[0]["source"], "self_calc")
        self.assertTrue(self.lake.exists(ZONE_PORTFOLIO_VALUATION_SELF,
                                         portfolio_file_id("pf1")))
        # 同日改值 ⇒ updated 覆盖；无有效指标 ⇒ 不写入
        agg2 = dict(agg, pe=11.0)
        self.assertEqual(self.svc.record_snapshot("pf1", "2026-12-17", agg2), "updated")
        self.assertEqual(self.svc.record_snapshot("pf2", "2026-12-17", {"pe": None}),
                         "")
        self.assertEqual(len(self.svc.load_history("pf1")), 1)
        self.assertAlmostEqual(self.svc.load_history("pf1").iloc[0]["pe"], 11.0)

    def test_percentiles_only_after_20_trading_days(self):
        days = [d.strftime("%Y-%m-%d")
                for d in pd.bdate_range(end="2026-12-16", periods=19)]
        for i, day in enumerate(days):
            agg = {"pe": 10.0 + i * 0.1, "pb": 2.0 + i * 0.01,
                   "roe": 0.12, "xilv": 2.0 + i * 0.01,
                   "components": 1, "pe_count": 1, "pb_count": 1,
                   "roe_count": 1, "xilv_count": 1}
            self.assertEqual(self.svc.record_snapshot("pf9", day, agg), "added")
        before = self.svc.with_percentiles("pf9", {"pe": 12.0, "pb": 2.2,
                                                   "roe": 0.12, "xilv": 2.2})
        self.assertEqual(before["history_n"], 19)
        self.assertIsNone(before["pe_pct"])
        self.assertIsNone(before["pb_pct"])
        self.assertIsNone(before["xilv_pct"])
        # 第 20 日入历史（2026-12-17）后才有组合自身分位
        self.assertEqual(self.svc.record_snapshot("pf9", "2026-12-17", {
            "pe": 12.0, "pb": 2.2, "roe": 0.12, "xilv": 2.2,
            "components": 1, "pe_count": 1, "pb_count": 1,
            "roe_count": 1, "xilv_count": 1}), "added")
        after = self.svc.with_percentiles("pf9", {"pe": 12.0, "pb": 2.2,
                                                  "roe": 0.12, "xilv": 2.2})
        self.assertEqual(after["history_n"], 20)
        self.assertIsNotNone(after["pe_pct"])
        self.assertIsNotNone(after["pb_pct"])
        self.assertIsNotNone(after["xilv_pct"])
        self.assertGreaterEqual(after["pe_pct"], 0.0)
        self.assertLessEqual(after["pe_pct"], 100.0)
        # 股息率 0 不参与分位；缺失保持 None
        zero = self.svc.with_percentiles("pf9", {"pe": None, "pb": None,
                                                 "roe": None, "xilv": 0.0})
        self.assertIsNone(zero["xilv_pct"])


if __name__ == "__main__":
    unittest.main()
