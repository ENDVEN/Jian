import tempfile
import unittest
from pathlib import Path

import pandas as pd

from config import settings
from data.corporate_action import audit_adjustments, normalize_actions
from data.market_db import DataLakeManager
from data.sync_service import ZONE_ETF, ZONE_KLINE, ZONE_KLINE_RAW


def _frame(dates, qfq=10.0, raw=10.0):
    return pd.DataFrame({
        "date": pd.to_datetime(dates), "open": qfq, "high": qfq,
        "low": qfq, "close": qfq, "volume": 100.0,
    })


class TestCorporateActionAudit(unittest.TestCase):
    def test_normalize_actions_drops_invalid(self):
        got = normalize_actions(pd.DataFrame({
            "symbol": ["600000", "600000", ""],
            "ex_date": ["2026-01-05", "bad", "2026-01-05"],
            "action_type": ["dividend", "dividend", "dividend"],
        }))
        self.assertEqual(len(got), 1)
        self.assertEqual(str(got.iloc[0]["ex_date"])[:10], "2026-01-05")

    def test_audit_detects_ratio_jump_and_stale_raw(self):
        with tempfile.TemporaryDirectory(prefix="jian_ca_") as tmp:
            old = settings.USER_DATA_DIR
            settings.USER_DATA_DIR = tmp
            try:
                lake = DataLakeManager()
                dates = pd.bdate_range("2026-01-05", periods=6)
                qfq = _frame(dates, qfq=10.0)
                raw = qfq.copy()
                raw.loc[raw.index >= 4, "close"] = 20.0
                lake.save_data(ZONE_KLINE, "600000", qfq)
                lake.save_data(ZONE_KLINE_RAW, "600000", raw)
                report = audit_adjustments(lake)
                self.assertEqual(report["both"], 1)
                self.assertEqual(report["scanned"], 1)
                self.assertEqual(report["ratio_jump_symbols"], 1)
                self.assertGreaterEqual(report["ratio_jump_total"], 1)
            finally:
                settings.USER_DATA_DIR = old


if __name__ == "__main__":
    unittest.main()
