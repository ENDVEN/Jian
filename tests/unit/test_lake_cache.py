"""共享 parquet 读取缓存单测（★2.59 / 交易系统性能阶段 A）。"""
from __future__ import annotations

import os
import tempfile
import time
import unittest

import pandas as pd

from config import settings
from data.lake_cache import (clear_shared_cache, load_shared_data,
                             shared_cache_stats)
from data.market_db import get_lake


class LakeCacheTest(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_lake_cache_")
        settings.USER_DATA_DIR = self._tmp.name
        clear_shared_cache()
        self.lake = get_lake()

    def tearDown(self):
        clear_shared_cache()
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_hit_returns_copy_and_miss_for_missing(self):
        df = pd.DataFrame({"date": ["2026-12-18"], "close": [4.0]})
        self.assertTrue(self.lake.save_data("etf_daily", "510300", df))
        got = load_shared_data(self.lake, "etf_daily", "510300")
        self.assertEqual(got["close"].tolist(), [4.0])
        # 命中返回副本：调用方修改不得污染缓存/下一次读取
        got.loc[0, "close"] = 99.0
        again = load_shared_data(self.lake, "etf_daily", "510300")
        self.assertIsNot(again, got)
        self.assertEqual(again["close"].tolist(), [4.0])
        self.assertEqual(shared_cache_stats()["entries"], 1)
        # 不存在文件/未注册分区安全返回空表
        empty = load_shared_data(self.lake, "etf_daily", "不存在")
        self.assertTrue(empty.empty)
        empty2 = load_shared_data(self.lake, "no_such_zone", "510300")
        self.assertTrue(empty2.empty)

    def test_invalidates_when_file_rewritten(self):
        first = pd.DataFrame({"date": ["2026-12-18"], "close": [4.0]})
        self.assertTrue(self.lake.save_data("etf_daily", "510300", first))
        self.assertEqual(load_shared_data(self.lake, "etf_daily", "510300")["close"].tolist(), [4.0])
        time.sleep(0.02)  # 确保 mtime_ns 变化可辨
        second = pd.DataFrame({"date": ["2026-12-18", "2026-12-19"],
                               "close": [4.0, 4.2]})
        self.assertTrue(self.lake.save_data("etf_daily", "510300", second))
        got = load_shared_data(self.lake, "etf_daily", "510300")
        self.assertEqual(len(got), 2)
        self.assertAlmostEqual(float(got["close"].iloc[-1]), 4.2)
        # 同路径旧键已被清理，不会无限累积
        self.assertEqual(shared_cache_stats()["entries"], 1)


if __name__ == "__main__":
    unittest.main()
