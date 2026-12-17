"""ETF/LOF → 跟踪指数基准映射单测（★2.42 / ETF-LOF P2）。"""
from __future__ import annotations

import unittest

from data.akshare_feed import INDEX_PRESETS, is_index_symbol
from data.etf_benchmarks import (ETF_TRACKING_INDICES, benchmark_for,
                                 common_tracking_index, tracking_index_for)


class TestEtfBenchmarks(unittest.TestCase):
    def test_all_entries_point_to_valid_index_presets(self):
        self.assertTrue(ETF_TRACKING_INDICES)
        for fund_code, (idx_symbol, idx_name) in ETF_TRACKING_INDICES.items():
            self.assertEqual(len(fund_code), 6, fund_code)
            self.assertTrue(fund_code.isdigit(), fund_code)
            self.assertIn(idx_symbol, INDEX_PRESETS, f"{fund_code} -> {idx_symbol}")
            self.assertEqual(INDEX_PRESETS[idx_symbol], idx_name)
            self.assertTrue(is_index_symbol(idx_symbol))

    def test_tracking_index_lookup(self):
        hit = tracking_index_for("510300")
        self.assertEqual(hit, {"symbol": "sh000300", "code": "000300", "name": "沪深300"})
        self.assertEqual(tracking_index_for("sh510300"), hit)
        self.assertEqual(tracking_index_for("sz159915")["symbol"], "sz399006")
        self.assertEqual(tracking_index_for("161725")["name"], "中证白酒")
        # 未收录/非基金/非法输入 ⇒ None（绝不猜）
        self.assertIsNone(tracking_index_for("600000"))
        self.assertIsNone(tracking_index_for("519999"))
        self.assertIsNone(tracking_index_for(""))
        self.assertIsNone(tracking_index_for("abc"))

    def test_benchmark_and_common_index(self):
        self.assertEqual(benchmark_for("510500"),
                         {"kind": "index", "code": "000905", "name": "中证500"})
        self.assertIsNone(benchmark_for("600519"))
        self.assertEqual(common_tracking_index(["510300", "510310"])["symbol"], "sh000300")
        self.assertEqual(common_tracking_index(["510300", "600000"])["code"], "000300")
        self.assertIsNone(common_tracking_index(["510300", "510500"]))
        self.assertIsNone(common_tracking_index(["600000"]))
        self.assertIsNone(common_tracking_index([]))


if __name__ == "__main__":
    unittest.main()
