import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from config import settings
from core.database import DatabaseManager
from core.engine import DataEngine
from data import akshare_feed as af
from data import roster_sync


class TestFundRosterFetch(unittest.TestCase):
    def test_fetch_fund_roster_normalizes_and_tags_kind(self):
        def fake(symbol):
            if symbol == "ETF基金":
                return pd.DataFrame({
                    "代码": ["sz159998", "510300"],
                    "名称": ["计算机ETF天弘", "沪深300ETF"],
                })
            return pd.DataFrame({
                "代码": ["sz169201"],
                "名称": ["浙商鼎盈LOF"],
            })

        with patch.object(af.ak, "fund_etf_category_sina", side_effect=fake):
            got = af.AkShareFeed.fetch_fund_roster()
        self.assertEqual(len(got), 3)
        self.assertEqual(set(got["symbol"]), {"159998", "510300", "169201"})
        self.assertEqual(dict(zip(got["symbol"], got["kind"])),
                         {"159998": "etf", "510300": "etf", "169201": "lof"})
        self.assertEqual(dict(zip(got["symbol"], got["name"]))["510300"], "沪深300ETF")


class TestFundRosterStore(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_fund_roster_")
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    @staticmethod
    def _roster():
        return pd.DataFrame({
            "symbol": ["510300", "159915"],
            "name": ["沪深300ETF", "创业板ETF"],
            "kind": ["etf", "etf"],
        })

    def test_upsert_keeps_old_rows_and_does_not_touch_stock_roster(self):
        db = DatabaseManager()
        self.assertEqual(db.update_fund_roster(self._roster()), 2)
        db.update_fund_roster(pd.DataFrame({
            "symbol": ["510300", "161725"],
            "name": ["沪深300ETF（新）", "招商中证白酒"],
            "kind": ["etf", "lof"],
        }))
        got = db.load_fund_roster().set_index("symbol")
        self.assertEqual(set(got.index), {"510300", "159915", "161725"})
        self.assertEqual(got.loc["510300", "name"], "沪深300ETF（新）")
        self.assertTrue(db.load_roster().empty)          # 绝不混进股票表

    def test_engine_fund_facade(self):
        db = DatabaseManager()
        db.update_fund_roster(self._roster())
        engine = DataEngine()
        self.assertEqual(engine.list_fund_symbols(), ["159915", "510300"])
        self.assertEqual(engine.fund_names()["510300"], "沪深300ETF")
        self.assertEqual(engine.search_fund_symbol("510300").iloc[0]["symbol"], "510300")
        self.assertTrue(engine.search_symbol("510300").empty)

    def test_engine_resolve_symbol_requires_real_roster_hit(self):
        db = DatabaseManager()
        db.update_market_roster(pd.DataFrame({
            "symbol": ["600000"], "name": ["浦发银行"]}))
        db.update_fund_roster(self._roster())
        engine = DataEngine()
        stock = engine.resolve_symbol("600000")
        self.assertEqual((stock["symbol"], stock["name"], stock["asset_type"]),
                         ("600000", "浦发银行", "stock"))
        fund = engine.resolve_symbol("sh510300")
        self.assertEqual((fund["symbol"], fund["name"], fund["asset_type"]),
                         ("510300", "沪深300ETF", "fund"))
        by_name = engine.resolve_symbol("沪深300ETF")
        self.assertEqual(by_name["symbol"], "510300")
        self.assertIsNone(engine.resolve_symbol("999999"))   # 随手输的代码必须落空


class TestFundRosterSync(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_fund_sync_")
        settings.USER_DATA_DIR = self._tmp.name
        self.db = DatabaseManager()

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_small_roster_is_rejected_without_touching_db(self):
        small = pd.DataFrame({"symbol": ["510300"], "name": ["沪深300ETF"], "kind": ["etf"]})
        with patch.object(roster_sync, "MIN_FUND_ROWS", 2), \
             patch.object(roster_sync.AkShareFeed, "fetch_fund_roster", return_value=small):
            rep = roster_sync.sync_fund_roster()
        self.assertFalse(rep["ok"])
        self.assertTrue(self.db.load_fund_roster().empty)

    def test_valid_roster_upserts(self):
        good = pd.DataFrame({
            "symbol": ["510300", "159915"],
            "name": ["沪深300ETF", "创业板ETF"],
            "kind": ["etf", "etf"],
        })
        with patch.object(roster_sync, "MIN_FUND_ROWS", 2), \
             patch.object(roster_sync.AkShareFeed, "fetch_fund_roster", return_value=good):
            rep = roster_sync.sync_fund_roster()
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["etf"], 2)
        self.assertEqual(len(self.db.load_fund_roster()), 2)


if __name__ == "__main__":
    unittest.main()
