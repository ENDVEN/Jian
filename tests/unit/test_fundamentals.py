import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

import pandas as pd

from config import settings
from data import akshare_feed as af
from data.fundamentals import (latest_report_date, normalize_fin_report,
                               normalize_valuation, report_date_arg)
from data.market_db import DataLakeManager
from data.sync_service import MarketSyncService, ZONE_FIN_REPORT, ZONE_VALUATION


class TestFundamentalsNormalize(unittest.TestCase):
    def test_latest_report_date_uses_deadline(self):
        self.assertEqual(latest_report_date(date(2026, 11, 26)), date(2026, 9, 30))
        self.assertEqual(latest_report_date(date(2026, 1, 15)), date(2025, 9, 30))
        self.assertEqual(latest_report_date(date(2026, 5, 1)), date(2026, 3, 31))

    def test_normalize_fin_report(self):
        raw = pd.DataFrame({
            "股票代码": ["600000", 1], "股票简称": ["浦发银行", "平安银行"],
            "每股收益": [1.23, 2.0], "营业总收入-营业总收入": [100.0, 200.0],
            "净利润-净利润": [10.0, 20.0], "净资产收益率": [11.5, 12.0],
            "最新公告日期": ["2026-04-29", "2026-04-30"],
            "所处行业": ["银行", "银行"],
        })
        out = normalize_fin_report(raw, "2026-03-31")
        self.assertEqual(list(out["symbol"]), ["600000", "000001"])
        self.assertEqual(out["report_date"].iloc[0], "2026-03-31")
        self.assertEqual(out["announce_date"].iloc[0], "2026-04-29")
        self.assertAlmostEqual(float(out["revenue"].iloc[0]), 100.0)
        self.assertAlmostEqual(float(out["roe"].iloc[0]), 11.5)

    def test_normalize_valuation_marks_asof(self):
        raw = pd.DataFrame({"symbol": ["600000", "510300"],
                            "pe": [8.0, None], "pb": [0.8, None],
                            "total_mktcap": [1e11, 4e10]})
        out = normalize_valuation(raw, "2026-11-26")
        self.assertEqual(set(out["symbol"]), {"600000", "510300"})
        self.assertEqual(set(out["date"]), {"2026-11-26"})
        self.assertAlmostEqual(float(out.loc[out.symbol == "600000", "pe"].iloc[0]), 8.0)

    def test_report_date_arg(self):
        self.assertEqual(report_date_arg("2026-09-30"), "20260930")


class TestFundamentalsSync(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_fund_")
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_refresh_fin_report_writes_period_file(self):
        df = normalize_fin_report(pd.DataFrame({
            "股票代码": ["600000"], "股票简称": ["浦发银行"],
            "每股收益": [1.0], "营业总收入-营业总收入": [100.0],
            "净利润-净利润": [10.0], "净资产收益率": [9.0],
        }), "2026-09-30")
        with patch.object(af.AkShareFeed, "fetch_fin_report", return_value=df):
            rep = MarketSyncService().refresh_fin_report("2026-09-30")
        self.assertTrue(rep["ok"])
        got = DataLakeManager().load_data(ZONE_FIN_REPORT, "2026-09-30")
        self.assertEqual(len(got), 1)
        self.assertEqual(got["report_date"].iloc[0], "2026-09-30")
        self.assertTrue(os.path.exists(os.path.join(
            self._tmp.name, "data_lake", "fundamentals", "report",
            "2026-09-30.parquet")))

    def test_refresh_valuation_writes_asof_file(self):
        df = normalize_valuation(pd.DataFrame({
            "symbol": ["600000"], "pe": [8.0], "pb": [0.8],
            "total_mktcap": [1e11]}), "2026-11-26")
        with patch.object(af.AkShareFeed, "fetch_valuation_snapshot", return_value=df):
            rep = MarketSyncService().refresh_valuation_daily(
                ["600000"], asof="2026-11-26")
        self.assertTrue(rep["ok"])
        got = DataLakeManager().load_data(ZONE_VALUATION, "2026-11-26")
        self.assertEqual(len(got), 1)
        self.assertEqual(got["date"].iloc[0], "2026-11-26")


if __name__ == "__main__":
    unittest.main()
