import os
import unittest
from unittest.mock import patch

import pandas as pd

from data import akshare_feed as af
from data.sync_service import DAILY_ZONES, MarketSyncService, ZONE_ETF


def _etf_frame():
    return pd.DataFrame({
        "date": ["2026-11-04", "2026-11-05"],
        "open": [4.0, 4.1], "high": [4.1, 4.2], "low": [3.9, 4.0],
        "close": [4.0, 4.1], "volume": [1000.0, 2000.0],
        "amount": [4000.0, 8200.0],
        "postVol": [float("nan"), float("nan")],
        "postAmt": [float("nan"), float("nan")],
    })


class TestEtfFeed(unittest.TestCase):
    def tearDown(self):
        af.last_fetch_error()

    def test_etf_daily_normalizes_and_drops_post_columns(self):
        with patch.object(af.ak, "fund_etf_hist_sina",
                          return_value=_etf_frame()) as fund:
            got = af.AkShareFeed.fetch_etf_daily("510300")
        fund.assert_called_once_with(symbol="sh510300")
        self.assertEqual(len(got), 2)
        self.assertNotIn("postVol", got.columns)
        self.assertNotIn("postAmt", got.columns)
        self.assertEqual(set(got["symbol"]), {"510300"})
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(got["date"]))
        self.assertEqual(af.last_fetch_error(), "")

    def test_daily_auto_routes_fund_before_stock(self):
        with patch.object(af.ak, "fund_etf_hist_sina",
                          return_value=_etf_frame()) as fund, \
             patch.object(af.ak, "stock_zh_a_daily") as stock:
            got = af.AkShareFeed.fetch_daily_auto("510300")
        self.assertEqual(len(got), 2)
        fund.assert_called_once_with(symbol="sh510300")
        stock.assert_not_called()

    def test_etf_volume_amount_mismatch_is_rejected(self):
        bad = _etf_frame()
        bad["amount"] = bad["amount"] * 100.0       # 模拟 100× 单位错误
        with patch.object(af.ak, "fund_etf_hist_sina", return_value=bad):
            got = af.AkShareFeed.fetch_etf_daily("510300")
        self.assertTrue(got.empty)
        self.assertIn("成交量", af.last_fetch_error())

    def test_few_etf_volume_amount_outliers_are_kept(self):
        # 源端零星空成交额/盘后修正行不能让整段数据被拒（实测 510300 4/3523）。
        n = 200
        df = pd.DataFrame({
            "close": [1.0] * n, "volume": [100.0] * n,
            "amount": [100.0] * n,
        })
        df.loc[0, "amount"] = 10000.0
        self.assertTrue(af.AkShareFeed._etf_volume_amount_ok(df, "510300"))

    def test_etf_daily_adjusted_marks_qfq(self):
        raw = _etf_frame()
        divs = pd.DataFrame({"date": pd.to_datetime(["2026-11-05"]),
                             "cumdiv": [0.1]})
        with patch.object(af.AkShareFeed, "fetch_etf_daily", return_value=raw), \
             patch.object(af.AkShareFeed, "fetch_etf_dividends", return_value=divs):
            got = af.AkShareFeed.fetch_etf_daily_adjusted("510300")
        self.assertEqual(got.attrs["etf_adjust"]["adjust"], "qfq")
        self.assertEqual(got.attrs["etf_adjust"]["div_last"], "2026-11-05")
        self.assertEqual(got.attrs["etf_adjust"]["boundary"], "2026-11-05")
        self.assertAlmostEqual(float(got["close"].iloc[0]), 4.0, places=6)
        self.assertAlmostEqual(float(got["close"].iloc[1]), 4.1, places=6)

    def test_dividend_fetch_failure_falls_back_raw(self):
        with patch.object(af.AkShareFeed, "fetch_etf_daily", return_value=_etf_frame()), \
             patch.object(af.AkShareFeed, "fetch_etf_dividends",
                          side_effect=RuntimeError("network down")):
            got = af.AkShareFeed.fetch_etf_daily_adjusted("510300")
        self.assertEqual(got.attrs["etf_adjust"]["adjust"], "raw")
        self.assertEqual(got.attrs["etf_adjust"]["reason"], "dividend_fetch_failed")
        self.assertAlmostEqual(float(got["close"].iloc[0]), 4.0)

    def test_sync_service_routes_etf_zone(self):
        sentinel = _etf_frame()
        with patch.object(af.AkShareFeed, "fetch_etf_daily_adjusted",
                          return_value=sentinel) as fund:
            got = MarketSyncService._fetch("510300", ZONE_ETF, "20260101")
        self.assertIs(got, sentinel)
        fund.assert_called_once_with("510300")
        self.assertIn(ZONE_ETF, DAILY_ZONES)

    def test_stock_route_unchanged(self):
        sentinel = pd.DataFrame({"date": pd.to_datetime(["2026-11-05"]),
                                 "open": [10.0], "high": [10.1], "low": [9.9],
                                 "close": [10.0], "volume": [100.0]})
        with patch.object(af.AkShareFeed, "fetch_a_share_daily",
                          return_value=sentinel) as stock, \
             patch.object(af.ak, "fund_etf_hist_sina") as fund:
            got = af.AkShareFeed.fetch_daily_auto("600000")
        self.assertIs(got, sentinel)
        stock.assert_called_once()
        fund.assert_not_called()

    def test_sina_decode_error_falls_back_to_lenient_source(self):
        frame = pd.DataFrame({
            "date": pd.to_datetime(["2026-09-14"]), "open": [9.9], "high": [10.1],
            "low": [9.8], "close": [10.0], "volume": [1000.0], "amount": [10000.0],
        })
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.dict(os.environ, {"JIAN_EM_DIRECT": "0",
                                     "JIAN_TENCENT_HISTORY": "0"}), \
             patch.object(af.ak, "stock_zh_a_daily",
                          side_effect=RuntimeError("No value to decode")), \
             patch("data.sina_history.fetch_daily", return_value=frame) as lenient, \
             patch.object(af.AkShareFeed, "_fetch_a_share_via_em",
                          return_value=pd.DataFrame()):
            got = af.AkShareFeed.fetch_a_share_daily("601059", "20240101", "20261216")
        self.assertEqual(len(got), 1)
        self.assertEqual(str(got.iloc[0]["date"])[:10], "2026-09-14")
        lenient.assert_called_once()
        self.assertEqual(af.last_fetch_error(), "")

    def test_sina_clean_empty_is_no_data_not_error(self):
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.dict(os.environ, {"JIAN_EM_DIRECT": "0",
                                     "JIAN_TENCENT_HISTORY": "0"}), \
             patch.object(af.ak, "stock_zh_a_daily",
                          side_effect=RuntimeError("No value to decode")), \
             patch("data.sina_history.fetch_daily", return_value=pd.DataFrame()), \
             patch.object(af.AkShareFeed, "_fetch_a_share_via_em",
                          return_value=pd.DataFrame()):
            got = af.AkShareFeed.fetch_a_share_daily("600005", "20240101", "20261216")
        self.assertTrue(got.empty)
        self.assertEqual(af.last_fetch_error(), "")

    def test_sina_true_error_keeps_error_for_retry(self):
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.dict(os.environ, {"JIAN_EM_DIRECT": "0",
                                     "JIAN_TENCENT_HISTORY": "0"}), \
             patch.object(af.ak, "stock_zh_a_daily",
                          side_effect=ConnectionError("Remote end closed")), \
             patch("data.sina_history.fetch_daily",
                   side_effect=ConnectionError("Remote end closed")), \
             patch.object(af.AkShareFeed, "_fetch_a_share_via_em",
                          return_value=pd.DataFrame()):
            got = af.AkShareFeed.fetch_a_share_daily("600000", "20240101", "20261216")
        self.assertTrue(got.empty)
        self.assertIn("新浪源", af.last_fetch_error())


if __name__ == "__main__":
    unittest.main()
