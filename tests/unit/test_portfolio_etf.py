import tempfile
import unittest

import pandas as pd

from config import settings
from core.portfolio_stats import (build_returns, holdings_rows, industry_mix,
                                  market_caps, nav_series)
from data.market_db import DataLakeManager

try:
    from ui.views.portfolio_view import PortfolioView
except ModuleNotFoundError as _qt_err:
    # 这组测试全部依赖 PortfolioView；unit job 不装 PyQt，明确跳过而不是报错。
    if _qt_err.name != "PyQt6":
        raise
    raise unittest.SkipTest("portfolio UI tests require PyQt6")


def _daily(symbol, closes, with_share=False):
    days = pd.bdate_range("2026-01-05", periods=len(closes))
    data = {
        "date": days,
        "open": closes, "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes], "close": closes,
        "volume": [1000.0] * len(closes), "symbol": [symbol] * len(closes),
    }
    if with_share:
        data["outstanding_share"] = [1.0e9] * len(closes)
    return pd.DataFrame(data)


class TestPortfolioEtfConnectivity(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_pf_etf_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = DataLakeManager()
        assert self.lake.save_data(
            "etf_daily", "510300", _daily("510300", [4.0, 4.1, 4.2]))
        assert self.lake.save_data(
            "kline_daily", "600000", _daily("600000", [10.0, 10.1, 10.2],
                                            with_share=True))
        self.pv = PortfolioView.__new__(PortfolioView)
        self.pv._lake = self.lake
        self.pv._cache = {}

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_frames_read_both_stock_and_etf_zones(self):
        frames = self.pv._frames(["510300", "600000"])
        self.assertEqual(set(frames), {"510300", "600000"})
        self.assertAlmostEqual(float(frames["510300"]["close"].iloc[-1]), 4.2)
        self.assertAlmostEqual(float(frames["600000"]["close"].iloc[-1]), 10.2)

    def test_nav_and_holdings_include_etf(self):
        frames = self.pv._frames(["510300", "600000"])
        days, rets = build_returns(frames)
        self.assertGreaterEqual(len(days), 2)
        nav = nav_series(days, rets, {"510300": 50.0, "600000": 50.0}, 0.0)
        self.assertGreater(len(nav), 0)
        rows = holdings_rows(["510300", "600000"], {"510300": "沪深300ETF"},
                             {"510300": 50.0, "600000": 50.0},
                             {"510300": 4.0, "600000": 10.0},
                             {"510300": 4.2, "600000": 10.2})
        self.assertTrue(all(r["data_ok"] for r in rows))

    def test_etf_has_no_cap_or_industry(self):
        frames = self.pv._frames(["510300", "600000"])
        caps, missing = market_caps(frames)
        self.assertIn("510300", missing)
        self.assertIn("600000", caps)
        mix = dict(industry_mix(
            [{"symbol": "510300", "weight": 50}, {"symbol": "600000", "weight": 50}],
            {"600000": "银行"}, 0.0, fund_symbols=["510300"]))
        self.assertEqual(mix["未分类（场内基金）"], 50)
        self.assertEqual(mix["银行"], 50)

    def test_load_daily_routes_by_asset_type(self):
        self.assertEqual(len(self.lake.load_daily("510300")), 3)
        self.assertEqual(len(self.lake.load_daily("600000")), 3)
        self.assertEqual(len(self.lake.load_daily("510300", asset_type="stock")), 0)


if __name__ == "__main__":
    unittest.main()
