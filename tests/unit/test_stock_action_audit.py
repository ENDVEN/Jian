import tempfile
import unittest

import pandas as pd

from config import settings
from data.market_db import DataLakeManager
from data.stock_action_audit import (audit_stock_actions,
                                     audit_stock_full,
                                     audit_stock_symbol,
                                     build_stock_events,
                                     combine_corporate_events,
                                     normalize_allotments,
                                     normalize_cninfo_actions,
                                     normalize_share_changes)
from data.sync_service import ZONE_KLINE, ZONE_KLINE_RAW


def _bars(dates, close=10.0):
    return pd.DataFrame({
        "date": pd.to_datetime(dates), "open": close, "high": close,
        "low": close, "close": close, "volume": 100.0,
    })


class TestStockActionAudit(unittest.TestCase):
    def setUp(self):
        self._old = settings.USER_DATA_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_stock_ca_")
        settings.USER_DATA_DIR = self._tmp.name
        self.lake = DataLakeManager()

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_normalize_cninfo_per_ten_shares(self):
        df = pd.DataFrame({
            "除权日": ["2026-01-05", "bad"],
            "分红类型": ["年度分红", "年度分红"],
            "派息比例": [2.0, 1.0],
            "送股比例": [1.0, 0.0],
            "转增比例": [3.0, 0.0],
        })
        got = normalize_cninfo_actions(df, "600000")
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(float(got.iloc[0]["cash_div"]), 0.2)
        self.assertAlmostEqual(float(got.iloc[0]["stock_div"]), 0.1)
        self.assertAlmostEqual(float(got.iloc[0]["transfer_div"]), 0.3)

    def test_normalize_share_changes_excludes_regular_report(self):
        df = pd.DataFrame({
            "变动日期": ["2006-05-12", "2006-06-30"],
            "变动原因": ["股权分置", "定期报告"],
            "总股本": [391500.0, 391500.0],
        })
        got = normalize_share_changes(df, "600000")
        self.assertEqual(len(got), 1)
        self.assertEqual(got.iloc[0]["action_type"], "股权分置")
        self.assertEqual(got.iloc[0]["source"], "cninfo_share_change")

    def test_normalize_allotments_per_ten_shares(self):
        df = pd.DataFrame({
            "除权基准日": ["2000-11-06"],
            "配股比例": [3.0], "配股价格": [8.0],
            "股权登记日": ["2000-11-03"],
        })
        got = normalize_allotments(df, "000001")
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(float(got.iloc[0]["rights_ratio"]), 0.3)
        self.assertAlmostEqual(float(got.iloc[0]["rights_price"]), 8.0)

    def test_corporate_event_explains_jump(self):
        raw = _bars(["2026-01-05", "2026-01-06", "2026-01-07",
                     "2026-01-20", "2026-01-21"], close=10.0)
        qfq = raw.copy()
        qfq.loc[qfq.index >= 3, "close"] = 12.0
        share = normalize_share_changes(pd.DataFrame({
            "变动日期": ["2026-01-19"], "变动原因": ["股权分置"],
        }), "600000")
        rep = audit_stock_full("600000", raw, qfq, pd.DataFrame(), share)
        self.assertEqual(rep["status"], "attributed_only")
        self.assertEqual(rep["unexplained_jumps"], [])
        self.assertEqual(len(rep["explained_jumps"]), 1)
        self.assertEqual(rep["explained_jumps"][0]["source"],
                         "cninfo_share_change")
        self.assertEqual(combine_corporate_events(None, share).iloc[0]["action_type"],
                         "股权分置")

    def test_audit_coverage_marks_after_raw_and_before_qfq(self):
        self.lake.save_data(ZONE_KLINE, "600000",
                            _bars(["2020-01-02", "2020-01-03", "2026-11-25"]))
        self.lake.save_data(ZONE_KLINE_RAW, "600000",
                            _bars(["2020-01-02", "2020-01-03", "2021-01-04"]))
        actions = normalize_cninfo_actions(pd.DataFrame({
            "除权日": ["2019-01-02", "2020-06-01", "2022-01-04"],
            "分红类型": ["年度分红", "年度分红", "年度分红"],
            "派息比例": [1.0, 1.0, 1.0],
            "送股比例": [0.0, 0.0, 0.0],
            "转增比例": [0.0, 0.0, 0.0],
        }), "600000")
        row = audit_stock_symbol(self.lake, "600000", actions)
        self.assertEqual(row["status"], "coverage_ok")
        self.assertEqual(row["events"], 3)
        self.assertEqual(row["in_raw"], 1)
        self.assertEqual(row["after_raw"], 1)
        self.assertEqual(row["before_qfq"], 1)

    def test_empty_audit(self):
        self.assertEqual(audit_stock_actions(self.lake)["symbols"], 0)

    def test_full_history_builds_cash_factor(self):
        raw = _bars(["2026-01-05", "2026-01-06", "2026-01-07"], close=10.0)
        events = normalize_cninfo_actions(pd.DataFrame({
            "除权日": ["2026-01-07"],
            "分红类型": ["年度分红"],
            "派息比例": [10.0],
            "送股比例": [0.0],
            "转增比例": [0.0],
        }), "600000")
        built, rebuilt, boundary = build_stock_events(raw, events)
        self.assertEqual(len(built), 1)
        self.assertAlmostEqual(built[0]["factor"], 0.9)
        self.assertEqual(boundary, "2026-01-07")
        # 事件日之前的价格乘 0.9；事件日本身不再调整。
        self.assertAlmostEqual(float(rebuilt["close"].iloc[0]), 9.0)
        self.assertAlmostEqual(float(rebuilt["close"].iloc[-1]), 10.0)
        rep = audit_stock_full("600000", raw, rebuilt, events)
        self.assertEqual(rep["status"], "verified")
        self.assertEqual(rep["verified_events"], 1)
        self.assertEqual(rep["common_rows"], 3)

    def test_full_history_flags_unexplained_jump(self):
        raw = _bars(["2026-01-05", "2026-01-06", "2026-01-07",
                     "2026-01-20", "2026-01-21"], close=10.0)
        events = normalize_cninfo_actions(pd.DataFrame({
            "除权日": ["2026-01-06"], "分红类型": ["年度分红"],
            "派息比例": [1.0], "送股比例": [0.0], "转增比例": [0.0],
        }), "600000")
        qfq = raw.copy()
        qfq.loc[qfq.index >= 3, "close"] = 12.0  # 远离事件日的 20% 跳变
        rep = audit_stock_full("600000", raw, qfq, events)
        self.assertTrue(rep["unexplained_jumps"])
        self.assertEqual(rep["status"], "unresolved")

    def test_early_low_price_rounding_is_explained(self):
        raw = pd.DataFrame({
            "date": pd.to_datetime(["1991-05-08", "1991-05-09"]),
            "open": [42.38, 42.17], "high": [42.38, 42.17],
            "low": [42.38, 42.17], "close": [42.38, 42.17], "volume": 100.0,
        })
        qfq = raw.copy()
        qfq["open"] = [0.28, 0.27]
        qfq["high"] = [0.28, 0.27]
        qfq["low"] = [0.28, 0.27]
        qfq["close"] = [0.28, 0.27]
        rep = audit_stock_full("000001", raw, qfq, pd.DataFrame())
        self.assertEqual(rep["status"], "data_quality_warning")
        self.assertEqual(rep["unexplained_jumps"], [])
        self.assertTrue(any(j.get("source") == "qfq_precision"
                            for j in rep["explained_jumps"]))

    def test_single_day_price_reversal_is_explained_as_anomaly(self):
        raw = pd.DataFrame({
            "date": pd.to_datetime(["1992-07-31", "1992-08-03", "1992-08-04"]),
            "open": [45.6, 14.44, 44.2], "high": [45.6, 14.44, 44.2],
            "low": [45.6, 14.44, 44.2], "close": [45.6, 14.44, 44.2],
            "volume": 100.0,
        })
        qfq = raw.copy()
        qfq["open"] = [0.58, 0.19, 0.57]
        qfq["high"] = [0.58, 0.19, 0.57]
        qfq["low"] = [0.58, 0.19, 0.57]
        qfq["close"] = [0.58, 0.19, 0.57]
        rep = audit_stock_full("000001", raw, qfq, pd.DataFrame())
        self.assertEqual(rep["status"], "data_quality_warning")
        self.assertEqual(rep["unexplained_jumps"], [])
        self.assertTrue(any(j.get("source") == "raw_price_anomaly"
                            for j in rep["explained_jumps"]))

    def test_full_history_flags_event_mismatch(self):
        raw = _bars(["2026-01-05", "2026-01-06", "2026-01-07"], close=10.0)
        events = normalize_cninfo_actions(pd.DataFrame({
            "除权日": ["2026-01-07"], "分红类型": ["年度分红"],
            "派息比例": [10.0], "送股比例": [0.0], "转增比例": [0.0],
        }), "600000")
        qfq = raw.copy()
        qfq.loc[qfq.index < 2, "close"] = 10.0  # 事件日应有 0.9 factor，但没有
        rep = audit_stock_full("600000", raw, qfq, events)
        self.assertTrue(rep["event_mismatches"])
        self.assertEqual(rep["status"], "factor_mismatch")

    def test_full_history_supports_stock_and_transfer(self):
        raw = _bars(["2026-01-05", "2026-01-06"], close=10.0)
        events = normalize_cninfo_actions(pd.DataFrame({
            "除权日": ["2026-01-06"],
            "分红类型": ["年度分红"],
            "派息比例": [10.0],
            "送股比例": [10.0],
            "转增比例": [10.0],
        }), "600000")
        built, rebuilt, _ = build_stock_events(raw, events)
        self.assertAlmostEqual(built[0]["factor"], (10.0 - 1.0) / (10.0 * 3.0))
        self.assertAlmostEqual(float(rebuilt["close"].iloc[0]), 3.0)


if __name__ == "__main__":
    unittest.main()
