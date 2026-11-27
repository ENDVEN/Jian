import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from config import settings
from core.database import DatabaseManager
from core.engine import DataEngine
from data import akshare_feed as af
from data import roster_sync
from data.futures import (combine_futures_rosters, is_future_code,
                          normalize_contract_roster, normalize_future_symbol,
                          normalize_main_roster, parse_future_symbol)
from data.lake_schema import schema_for
from data.market_db import DataLakeManager
from data.sync_service import (MarketSyncService, ThrottlePolicy, ZONE_FUTURES,
                               ZONE_KLINE)


def _main_raw():
    return pd.DataFrame({
        "symbol": ["LI0", "RB0", "ZZ0"],
        "exchange": ["gfex", "shfe", "test"],
        "name": ["氢氧化锂连续", "螺纹钢连续", "测试新品种连续"],
    })


def _contract_raw():
    return pd.DataFrame({
        "市场简称": ["广期所", "广期所", "上期所"],
        "合约中文代码": ["氢氧化锂2706", "氢氧化锂主连", "螺纹钢2705"],
        "合约代码": ["li2706", "lim", "rb2705"],
    })


def _future_bar(symbol="LI0"):
    return pd.DataFrame({
        "date": pd.to_datetime(["2026-11-26", "2026-11-27"]),
        "open": [71880.0, 69400.0], "high": [73180.0, 76880.0],
        "low": [69140.0, 68980.0], "close": [69600.0, 73660.0],
        "volume": [74260.0, 123454.0], "open_interest": [9830.0, 14870.0],
        "symbol": [symbol, symbol],
    })


class TestFutureCodes(unittest.TestCase):
    def test_root_main_and_contract_are_not_concatenated(self):
        self.assertEqual(normalize_future_symbol("LI"), "LI0")
        self.assertEqual(normalize_future_symbol("li0"), "LI0")
        self.assertEqual(normalize_future_symbol("LI2706"), "LI2706")
        self.assertEqual(parse_future_symbol("RB2605")["kind"], "contract")
        self.assertEqual(parse_future_symbol("V0")["root"], "V")

    def test_stock_etf_and_malformed_are_rejected(self):
        for code in ("600000", "510300", "sh600000", "RB00", "RB26050",
                     "ETF", ""):
            self.assertIsNone(parse_future_symbol(code), code)
            self.assertFalse(is_future_code(code), code)

    def test_new_variety_is_dynamic_not_whitelisted(self):
        main = normalize_main_roster(_main_raw())
        self.assertIn("LI0", set(main["symbol"]))
        self.assertIn("ZZ0", set(main["symbol"]))       # 虚构品种也能被接收
        self.assertEqual(main.set_index("symbol").loc["LI0", "exchange"], "gfex")

    def test_contract_roster_keeps_month_and_drops_main_alias(self):
        got = normalize_contract_roster(_contract_raw())
        self.assertEqual(set(got["symbol"]), {"LI2706", "RB2705"})
        self.assertEqual(got.set_index("symbol").loc["LI2706", "root"], "LI")
        self.assertEqual(got.set_index("symbol").loc["LI2706", "exchange"], "gfex")
        combined = combine_futures_rosters(normalize_main_roster(_main_raw()), got)
        self.assertEqual(len(combined), 5)


class TestFutureFeed(unittest.TestCase):
    def test_fetch_main_root_normalizes_and_keeps_open_interest(self):
        raw = pd.DataFrame({
            "日期": ["2026-11-26", "2026-11-27"],
            "开盘价": [71880, 69400], "最高价": [73180, 76880],
            "最低价": [69140, 68980], "收盘价": [69600, 73660],
            "成交量": [74260, 123454], "持仓量": [9830, 14870],
            "动态结算价": [70540, 71820],
        })
        with patch.object(af.ak, "futures_main_sina", return_value=raw) as src:
            got = af.AkShareFeed.fetch_futures_daily("LI")
        src.assert_called_once_with(symbol="LI0", start_date="19900101",
                                    end_date="22220101")
        self.assertEqual(set(got["symbol"]), {"LI0"})
        self.assertIn("open_interest", got.columns)
        self.assertNotIn("动态结算价", got.columns)
        self.assertEqual(float(got["open_interest"].iloc[-1]), 14870.0)

    def test_fetch_contract_keeps_contract_code(self):
        raw = pd.DataFrame({
            "date": ["2026-11-26", "2026-11-27"],
            "open": [71880.0, 69400.0], "high": [73180.0, 76880.0],
            "low": [69140.0, 68980.0], "close": [69600.0, 73660.0],
            "volume": [74260.0, 123454.0], "hold": [9830.0, 14870.0],
            "settle": [70540.0, 71820.0],
        })
        with patch.object(af.ak, "futures_zh_daily_sina", return_value=raw) as src:
            got = af.AkShareFeed.fetch_futures_daily("li2706")
        src.assert_called_once_with(symbol="LI2706")
        self.assertEqual(set(got["symbol"]), {"LI2706"})
        self.assertIn("open_interest", got.columns)

    def test_dynamic_roster_includes_lithium_hydroxide(self):
        with patch.object(af.ak, "futures_display_main_sina", return_value=_main_raw()), \
             patch.object(af.ak, "futures_hist_table_em", return_value=_contract_raw()):
            got = af.AkShareFeed.fetch_futures_roster()
        self.assertIn("LI0", set(got["symbol"]))
        self.assertIn("LI2706", set(got["symbol"]))
        self.assertEqual(got.set_index("symbol").loc["LI0", "name"], "氢氧化锂连续")

    def test_contract_source_failure_keeps_main(self):
        with patch.object(af.ak, "futures_display_main_sina", return_value=_main_raw()), \
             patch.object(af.ak, "futures_hist_table_em",
                          side_effect=RuntimeError("network down")):
            got = af.AkShareFeed.fetch_futures_roster()
        self.assertEqual(set(got["symbol"]), {"LI0", "RB0", "ZZ0"})


class TestFutureStore(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_future_")
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_roster_store_and_engine_facade(self):
        main = normalize_main_roster(_main_raw())
        contract = normalize_contract_roster(_contract_raw())
        db = DatabaseManager()
        self.assertEqual(db.update_futures_roster(
            combine_futures_rosters(main, contract)), 5)
        eng = DataEngine()
        self.assertIn("LI0", eng.list_futures_symbols("main"))
        self.assertEqual(eng.future_names()["LI0"], "氢氧化锂连续")
        self.assertEqual(eng.search_futures_symbol("氢氧化锂").iloc[0]["symbol"], "LI0")
        self.assertEqual(eng.resolve_symbol("LI0")["asset_type"], "future")
        self.assertEqual(eng.resolve_symbol("LI2706")["kind"], "contract")

    def test_future_zone_routing_and_guards(self):
        lake = DataLakeManager()
        self.assertIn("futures_daily", lake.zones)
        self.assertEqual(lake.daily_zone_for("LI0"), ZONE_FUTURES)
        self.assertEqual(lake.daily_zone_for("LI2706"), ZONE_FUTURES)
        self.assertEqual(lake.daily_zone_for("600000"), ZONE_KLINE)
        bar = _future_bar("LI0")
        self.assertFalse(lake.save_data(ZONE_KLINE, "LI0", bar))
        stock = bar.copy()
        stock["symbol"] = "600000"
        self.assertFalse(lake.save_data(ZONE_FUTURES, "600000", stock))
        self.assertTrue(lake.save_data(ZONE_FUTURES, "LI0", bar))
        self.assertEqual(len(lake.load_data(ZONE_FUTURES, "LI0")), 2)
        self.assertEqual(set(schema_for(ZONE_FUTURES).optional),
                         {"amount", "open_interest"})

    def test_sync_roster_refreshes_dynamic_futures_table(self):
        dynamic = combine_futures_rosters(
            normalize_main_roster(_main_raw()),
            normalize_contract_roster(_contract_raw()))
        with patch.object(roster_sync, "MIN_FUTURE_MAIN_ROWS", 1), \
             patch.object(roster_sync.AkShareFeed,
                          "fetch_futures_roster", return_value=dynamic):
            rep = roster_sync.sync_futures_roster()
        self.assertTrue(rep["ok"])
        self.assertIn("LI0", rep["main_symbols"])
        self.assertEqual(rep["futures_main"], 3)
        self.assertEqual(len(DatabaseManager().load_futures_roster()), 5)


class TestFutureSyncRoute(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_future_sync_")
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_fetch_routes_futures_zone(self):
        sentinel = _future_bar("LI0")
        with patch.object(af.AkShareFeed, "fetch_futures_daily",
                          return_value=sentinel) as src:
            got = MarketSyncService._fetch("LI0", ZONE_FUTURES, "20260101")
        self.assertIs(got, sentinel)
        src.assert_called_once_with("LI0", start_date="20260101")
        self.assertNotIn(ZONE_FUTURES, __import__(
            "data.sync_service", fromlist=["DAILY_ZONES"]).DAILY_ZONES)

    def test_refresh_one_writes_future_file_and_keeps_contract_code(self):
        with patch.object(af.AkShareFeed, "fetch_futures_daily",
                          return_value=_future_bar("LI2706")):
            rep = MarketSyncService().refresh_one(
                "li2706", zone=ZONE_FUTURES, force_full=True,
                policy=ThrottlePolicy(skip_fresh=False, max_retries=0),
                sleep_fn=lambda _s: None)
        self.assertTrue(rep["ok"])
        self.assertEqual((rep["symbol"], rep["key"]), ("LI2706", "LI2706"))
        got = DataLakeManager().load_data(ZONE_FUTURES, "LI2706")
        self.assertEqual(len(got), 2)
        self.assertEqual(set(got["symbol"]), {"LI2706"})


if __name__ == "__main__":
    unittest.main()
