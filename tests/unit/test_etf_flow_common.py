"""交易系统共用工具单测（★2.59 质量批次 1：基准读取与 mtime 工具）。"""
from __future__ import annotations

import os
import tempfile
import unittest

import pandas as pd

from config import settings
from data.etf_flow_common import (BENCHMARK_CODE, BENCHMARK_NAME, file_mtime,
                                  load_benchmark_history)
from data.index_valuation_history import (HISTORY_COLUMNS,
                                          ZONE_INDEX_VALUATION_HISTORY)
from data.market_db import get_lake


class EtfFlowCommonTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_etf_common_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = get_lake()

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_file_mtime_missing_and_existing(self):
        self.assertEqual(file_mtime(os.path.join(self._tmp.name, "缺失文件")), 0.0)
        p = os.path.join(self._tmp.name, "x.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("ok")
        self.assertGreater(file_mtime(p), 0.0)

    def test_benchmark_missing_degrades_and_as_of_truncates(self):
        out = load_benchmark_history(self.lake)
        self.assertEqual(out["name"], BENCHMARK_NAME)
        self.assertEqual(out["code"], BENCHMARK_CODE)
        self.assertEqual(out["source"], "missing")
        self.assertEqual(out["series"], [])
        dates = ["2026-11-02", "2026-11-03", "2026-11-04"]
        df = pd.DataFrame({
            "date": dates,
            "pe": [16.0] * 3, "pb": [1.5] * 3, "xilv": [2.0] * 3,
            "roe": [0.09] * 3, "close": [4800.0, 4810.0, 4820.0],
            "source": ["test"] * 3,
            "fetched_at": ["2026-12-15 20:00:00"] * 3,
        })[list(HISTORY_COLUMNS)]
        self.assertTrue(self.lake.save_data(ZONE_INDEX_VALUATION_HISTORY,
                                            BENCHMARK_CODE, df))
        cut = load_benchmark_history(self.lake, as_of="2026-11-03")
        self.assertEqual(cut["source"], "index_valuation_history")
        self.assertEqual([r["date"] for r in cut["series"]],
                         ["2026-11-02", "2026-11-03"])
        self.assertAlmostEqual(cut["series"][-1]["close"], 4810.0)


if __name__ == "__main__":
    unittest.main()
