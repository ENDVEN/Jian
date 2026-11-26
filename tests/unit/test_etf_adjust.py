import os
import tempfile
import unittest

import pandas as pd

from data.etf_adjust import (compute_etf_qfq, delete_etf_adjust_meta,
                             read_etf_adjust_meta, write_etf_adjust_meta)


def _daily(dates, closes):
    return pd.DataFrame({
        "date": pd.to_datetime(dates),
        "open": closes, "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes], "close": closes,
        "volume": [1000.0] * len(closes), "symbol": ["510300"] * len(closes),
    })


def _divs(rows):
    return pd.DataFrame(rows, columns=["date", "cumdiv"])


class TestEtfAdjust(unittest.TestCase):
    def test_later_event_removes_gap_after_boundary(self):
        # 首条分红记录晚于日线起点 ⇒ 更早区间保持不复权；第二个事件起的跳空仍要消除。
        daily = _daily(
            ["2026-01-15", "2026-01-16", "2026-01-19", "2026-02-02", "2026-02-03"],
            [10.0, 10.2, 9.2, 8.2, 8.2])
        divs = _divs([("2026-01-19", 1.0), ("2026-02-02", 2.0)])
        got, meta = compute_etf_qfq(daily, divs)
        self.assertEqual(meta["adjust"], "qfq")
        self.assertEqual(meta["boundary"], "2026-01-19")
        self.assertEqual(meta["div_last"], "2026-02-02")
        self.assertAlmostEqual(float(got["close"].iloc[1]), 10.2)   # 分界日之前不复权
        self.assertAlmostEqual(float(got["close"].iloc[2]), 8.2)    # 第二个事件跳空被消除
        self.assertAlmostEqual(float(got["close"].iloc[3]), 8.2)

    def test_non_monotonic_dividend_falls_back_to_raw(self):
        daily = _daily(["2026-01-15", "2026-01-16"], [10.0, 10.1])
        got, meta = compute_etf_qfq(daily, _divs([
            ("2026-01-15", 1.0), ("2026-01-16", 0.9)]))
        self.assertEqual(meta["adjust"], "raw")
        self.assertEqual(meta["reason"], "dividend_not_monotonic")
        self.assertAlmostEqual(float(got["close"].iloc[-1]), 10.1)

    def test_early_history_before_first_event_is_raw_and_marked(self):
        daily = _daily(["2026-01-05", "2026-01-06", "2026-02-02", "2026-02-03"],
                       [10.0, 10.1, 9.0, 9.1])
        divs = _divs([("2026-02-02", 1.0)])
        got, meta = compute_etf_qfq(daily, divs)
        self.assertEqual(meta["adjust"], "qfq")
        self.assertEqual(meta["boundary"], "2026-02-02")
        self.assertAlmostEqual(float(got["close"].iloc[0]), 10.0)   # 更早区间保持不复权
        self.assertAlmostEqual(float(got["close"].iloc[1]), 10.1)
        self.assertAlmostEqual(float(got["close"].iloc[2]), 9.0)

    def test_suspected_split_stops_adjustment(self):
        daily = _daily(["2026-01-05", "2026-01-06"], [10.0, 5.0])
        got, meta = compute_etf_qfq(daily, _divs([("2026-01-06", 1.0)]))
        self.assertEqual(meta["adjust"], "raw")
        self.assertEqual(meta["reason"], "suspected_split")
        self.assertAlmostEqual(float(got["close"].iloc[-1]), 5.0)

    def test_meta_roundtrip_and_delete(self):
        folder = tempfile.mkdtemp(prefix="jian_etf_meta_")
        self.assertTrue(write_etf_adjust_meta(folder, "510300", {"adjust": "qfq"}))
        self.assertEqual(read_etf_adjust_meta(folder, "510300")["adjust"], "qfq")
        self.assertTrue(os.path.exists(os.path.join(folder, "510300.meta.json")))
        delete_etf_adjust_meta(folder, "510300")
        self.assertEqual(read_etf_adjust_meta(folder, "510300"), {})


if __name__ == "__main__":
    unittest.main()
