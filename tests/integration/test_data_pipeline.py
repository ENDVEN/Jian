"""Integration 层：真实数据湖 + 同步门面 + 多模块，但**不碰网络、不碰用户目录**。

比 unit 多走“写盘 → 读门面 → 分区隔离”的跨模块路径；CI 使用 tests/seed_data.py。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from config import settings
from data import akshare_feed as af
from data.market_db import get_lake
from data.market_store import MarketDataStore
from data.quality import audit_zone
from data.sync_service import (MarketSyncService, ThrottlePolicy, ZONE_FUTURES,
                               ZONE_KLINE)
from tests.seed_data import seed_lake


def _future_bars(symbol: str) -> pd.DataFrame:
    days = pd.bdate_range("2026-01-05", periods=4)
    return pd.DataFrame({
        "date": days, "open": [70000.0] * 4, "high": [71000.0] * 4,
        "low": [69000.0] * 4, "close": [70500.0] * 4,
        "volume": [1000.0] * 4, "open_interest": [500.0] * 4,
        "symbol": [symbol] * 4,
    })


class TestDataPipeline(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._old_cat = os.environ.get("JIAN_CATALOG")
        os.environ["JIAN_CATALOG"] = "0"
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_integration_")
        settings.USER_DATA_DIR = self._tmp.name
        self.info = seed_lake(self._tmp.name)

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        if self._old_cat is None:
            os.environ.pop("JIAN_CATALOG", None)
        else:
            os.environ["JIAN_CATALOG"] = self._old_cat
        self._tmp.cleanup()

    def test_seed_is_readable_through_facade(self):
        store = MarketDataStore()
        stock = store.history("600000", ZONE_KLINE)
        self.assertEqual(len(stock), 24)
        self.assertIs(store.lake, get_lake())
        self.assertIn("LI0", get_lake().list_zone(ZONE_FUTURES))

    def test_futures_sync_lands_in_separate_zone(self):
        with patch.object(af.AkShareFeed, "fetch_futures_daily",
                          return_value=_future_bars("LI2706")):
            rep = MarketSyncService().refresh_one(
                "li2706", zone=ZONE_FUTURES, force_full=True,
                policy=ThrottlePolicy(skip_fresh=False, max_retries=0),
                sleep_fn=lambda _s: None)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["key"], "LI2706")
        self.assertTrue(get_lake().exists(ZONE_FUTURES, "LI2706"))
        self.assertFalse(get_lake().exists(ZONE_KLINE, "LI2706"))

    def test_quality_audit_reads_seeded_zone(self):
        report = audit_zone(get_lake(), ZONE_FUTURES)
        self.assertFalse(report["aborted"])
        self.assertEqual(report["scanned"], 1)
        self.assertEqual(report["bad"], 0)
        self.assertEqual(report["rows"], 6)


if __name__ == "__main__":
    unittest.main()
