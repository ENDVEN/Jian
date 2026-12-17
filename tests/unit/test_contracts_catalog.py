import os
import tempfile
import unittest

import pandas as pd

from config import settings
from data.asset_codes import is_fund_code
from data.catalog import Catalog
from data.contracts import AssetId, QualityReport, spec_for
from data.lake_schema import schema_for
from data.market_db import DataLakeManager
from data.sync_service import ZONE_KLINE


class TestContracts(unittest.TestCase):
    def test_asset_id_normalized(self):
        a = AssetId(" 600000 ", " cn ", " STOCK ").normalized()
        self.assertEqual(a.code, "600000")
        self.assertEqual(a.market, "CN")
        self.assertEqual(a.asset_type, "stock")
        self.assertEqual(str(a), "CN:stock:600000")

    def test_dataset_spec(self):
        spec = spec_for("bar_daily")
        self.assertEqual(spec.adjust, "qfq")
        self.assertIn("close", spec.required)
        self.assertEqual(spec.validate_columns(["date", "open", "close"]),
                         ["high", "low", "volume"])
        with self.assertRaises(KeyError):
            spec_for("no_such_dataset")

    def test_quality_report(self):
        q = QualityReport("sina", 10, 8)
        self.assertTrue(q.ok)
        self.assertIn("8/10", q.summary_line())
        q.throttled = True
        self.assertFalse(q.ok)
        self.assertIn("限流", q.summary_line())


class TestCatalogSwitch(unittest.TestCase):
    def test_disabled_defaults_to_memory_and_creates_no_file(self):
        # ★2.11：JIAN_CATALOG=0 必须在 Catalog 默认路径层生效，
        #   否则 UI 只读调用仍会在用户目录建真实 catalog.sqlite。
        old_env = os.environ.get("JIAN_CATALOG")
        old_data = settings.USER_DATA_DIR
        tmp = tempfile.TemporaryDirectory(prefix="jian_catalog_off_")
        settings.USER_DATA_DIR = tmp.name
        os.environ["JIAN_CATALOG"] = "0"
        try:
            cat = Catalog()
            self.assertEqual(cat.path, ":memory:")
            self.assertFalse(os.path.exists(
                os.path.join(tmp.name, "data_lake", "catalog.sqlite")))
        finally:
            settings.USER_DATA_DIR = old_data
            if old_env is None:
                os.environ.pop("JIAN_CATALOG", None)
            else:
                os.environ["JIAN_CATALOG"] = old_env
            tmp.cleanup()


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_catalog_")
        self._old = settings.USER_DATA_DIR
        settings.USER_DATA_DIR = self._tmp.name
        self.cat = Catalog(os.path.join(self._tmp.name, "catalog.sqlite"))

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_register_record_summary(self):
        self.cat.register_specs()
        self.cat.record("bar_daily", "600000", last_date="2026-11-04",
                        rows=100, source="test")
        self.cat.record("bar_daily", "000001", last_date="2026-11-05",
                        rows=200, source="test")
        got = self.cat.get("bar_daily", "600000")
        self.assertEqual(got["rows"], 100)
        self.assertEqual(got["last_date"], "2026-11-04")
        summary = self.cat.summary("bar_daily")
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["covered"], 2)
        self.assertEqual(summary["rows"], 300)
        self.assertEqual(summary["last_date"], "2026-11-05")
        self.assertEqual(summary["sources"], ["test"])

    def test_scan_inventory(self):
        lake = DataLakeManager()
        for sym, day in (("600000", "2026-11-04"), ("000001", "2026-11-05")):
            df = pd.DataFrame({
                "date": pd.to_datetime([day]),
                "open": [10.0], "high": [10.1], "low": [9.9],
                "close": [10.0], "volume": [1000.0],
            })
            self.assertTrue(lake.save_data(ZONE_KLINE, sym, df))
        n = self.cat.scan_inventory(lake, ZONE_KLINE, "bar_daily", source="lake")
        self.assertEqual(n, 2)
        summary = self.cat.summary("bar_daily")
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["last_date"], "2026-11-05")


class TestEtfPartition(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_etf_part_")
        self._old = settings.USER_DATA_DIR
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_etf_zone_and_schema(self):
        lake = DataLakeManager()
        self.assertIn("etf_daily", lake.zones)
        self.assertTrue(lake.zones["etf_daily"].endswith(
            os.path.join("etf", "daily")))
        self.assertTrue(os.path.isdir(lake.zones["etf_daily"]))

        sch = schema_for("etf_daily")
        self.assertEqual(set(sch.required), set(schema_for("kline_daily").required))
        self.assertIn("amount", sch.optional)
        self.assertNotIn("turnover", sch.optional)
        self.assertNotIn("outstanding_share", sch.optional)
        self.assertEqual(spec_for("etf_daily").optional, ("amount",))

    def test_etf_parquet_without_turnover_is_not_error(self):
        lake = DataLakeManager()
        df = pd.DataFrame({
            "date": pd.to_datetime(["2026-11-04"]),
            "open": [4.0], "high": [4.1], "low": [3.9], "close": [4.0],
            "volume": [1000.0], "amount": [4000.0], "symbol": ["510300"],
        })
        self.assertTrue(lake.save_data("etf_daily", "510300", df))
        got = lake.load_data("etf_daily", "510300")
        self.assertEqual(len(got), 1)
        self.assertNotIn("turnover", got.columns)
        from data.lake_schema import split_columns
        parts = split_columns(got, "etf_daily")
        self.assertEqual(parts["missing_required"], [])
        self.assertNotIn("turnover", parts["missing_optional"])

    def test_etf_cannot_be_saved_into_stock_zones(self):
        lake = DataLakeManager()
        df = pd.DataFrame({
            "date": pd.to_datetime(["2026-11-04"]),
            "open": [4.0], "high": [4.1], "low": [3.9], "close": [4.0],
            "volume": [1000.0], "symbol": ["510300"],
        })
        self.assertFalse(lake.save_data("kline_daily", "510300", df))
        self.assertFalse(lake.save_data("kline_daily_raw", "510300", df))
        self.assertFalse(lake.exists("kline_daily", "510300"))
        self.assertTrue(lake.save_data("etf_daily", "510300", df))
        # 53/55 前缀同样受护栏保护
        df530 = df.assign(symbol="530000")
        self.assertFalse(lake.save_data("kline_daily", "530000", df530))
        self.assertTrue(lake.save_data("etf_daily", "530000", df530))

    def test_fund_code_and_daily_zone_routing(self):
        self.assertTrue(is_fund_code("510300"))
        self.assertTrue(is_fund_code("sh510300"))
        self.assertTrue(is_fund_code("sz159915"))
        self.assertTrue(is_fund_code("161725"))
        self.assertTrue(is_fund_code("530000"))    # ★2.42：上证 530xxx/551xxx ETF
        self.assertTrue(is_fund_code("sh551030"))
        self.assertFalse(is_fund_code("600000"))

        route = DataLakeManager.daily_zone_for
        self.assertEqual(route("510300"), "etf_daily")
        self.assertEqual(route("sz159915"), "etf_daily")
        self.assertEqual(route("530000"), "etf_daily")
        self.assertEqual(route("551030"), "etf_daily")
        self.assertEqual(route("600000"), "kline_daily")
        # 显式资产类型优先于代码段（名单确认后不靠猜）
        self.assertEqual(route("510300", asset_type="stock"), "kline_daily")
        self.assertEqual(route("600000", asset_type="etf"), "etf_daily")


if __name__ == "__main__":
    unittest.main()
