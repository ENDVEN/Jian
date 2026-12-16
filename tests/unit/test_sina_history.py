import unittest
from unittest.mock import patch

import pandas as pd

from data import sina_history as sh


class TestSinaHistoryParse(unittest.TestCase):
    def test_parse_hist_js_decodes_and_normalizes_timezone(self):
        rows = [{
            "date": "2026-12-16T00:00:00.000Z", "open": "10", "high": "11",
            "low": "9", "close": "10.5", "volume": "100", "amount": "1050",
            "prevclose": 10, "postVol": 1, "postAmt": 2,
        }]
        df = sh.parse_hist_js('var KLC_K2_sh600000="ENC";',
                             decoder=lambda _enc: rows)
        self.assertEqual(len(df), 1)
        self.assertEqual(list(df.columns), ["open", "high", "low", "close", "volume", "amount"])
        self.assertEqual(str(df.index[0])[:10], "2026-12-16")
        self.assertIsNone(df.index.tz)

    def test_parse_hist_js_empty_or_bad_is_empty(self):
        self.assertTrue(sh.parse_hist_js("").empty)
        self.assertTrue(sh.parse_hist_js('var KLC_K2_sh600000="";').empty)
        self.assertTrue(sh.parse_hist_js('var x="ENC";', decoder=lambda _e: None).empty)
        self.assertTrue(sh.parse_hist_js('var x="ENC";', decoder=lambda _e: []).empty)

    def test_parse_amount_js_null_is_empty_not_error(self):
        text = "var KKE_ShareAmount_sh601059=(null);"
        self.assertTrue(sh.parse_amount_js(text).empty)

    def test_parse_amount_js_converts_units_and_dedups(self):
        text = ('var KKE_ShareAmount_sh600519=([{"date":"2024-01-02","amount":100},'
                '{"date":"2024-01-02","amount":200},{"date":"2024-01-03","amount":300}]);')
        df = sh.parse_amount_js(text)
        self.assertEqual(len(df), 2)
        self.assertEqual(float(df.iloc[0]["outstanding_share"]), 200 * 10000.0)
        self.assertEqual(float(df.iloc[1]["outstanding_share"]), 300 * 10000.0)

    def test_parse_qfq_js_valid_and_empty(self):
        df = sh.parse_qfq_js(
            'var sh600000qfq={"total":1,"data":[{"d":"2020-01-02","f":"1.25"}]};')
        self.assertEqual(len(df), 1)
        self.assertAlmostEqual(float(df.iloc[0]["qfq_factor"]), 1.25, places=6)
        self.assertTrue(sh.parse_qfq_js('var sh689009qfq={"total":0,"data":[]};').empty)
        self.assertTrue(sh.parse_qfq_js("not json").empty)


class TestSinaHistoryFetch(unittest.TestCase):
    @staticmethod
    def _hist():
        idx = pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03"]), name="date")
        return pd.DataFrame({
            "open": [20.0, 22.0], "high": [21.0, 23.0], "low": [19.0, 21.0],
            "close": [20.0, 22.0], "volume": [100.0, 200.0],
            "amount": [2000.0, 4400.0],
        }, index=idx)

    def test_missing_amount_is_optional_and_qfq_applied(self):
        def fake_get(url, timeout=15.0):
            if "hisdata_klc2" in url:
                return "hist"
            if "ShareAmount" in url:
                return "var KKE_ShareAmount_sh600000=(null);"
            if "qfq.js" in url:
                return 'var sh600000qfq={"total":1,"data":[{"d":"2023-12-01","f":"2.0"}]};'
            raise AssertionError(url)

        with patch.object(sh, "_get_text", side_effect=fake_get), \
             patch.object(sh, "parse_hist_js", return_value=self._hist()):
            out = sh.fetch_daily("sh600000", "20240102", "20240103", adjust="qfq")
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out.iloc[0]["close"]), 10.0, places=2)
        self.assertEqual(float(out.iloc[0]["amount"]), 2000.0)
        self.assertNotIn("outstanding_share", out.columns)
        self.assertNotIn("turnover", out.columns)
        self.assertIn("date", out.columns)

    def test_qfq_no_events_keeps_raw_prices(self):
        def fake_get(url, timeout=15.0):
            if "hisdata_klc2" in url:
                return "hist"
            if "ShareAmount" in url:
                return "var KKE_ShareAmount_sh689009=(null);"
            if "qfq.js" in url:
                return 'var sh689009qfq={"total":0,"data":[]};'
            raise AssertionError(url)

        with patch.object(sh, "_get_text", side_effect=fake_get), \
             patch.object(sh, "parse_hist_js", return_value=self._hist()):
            out = sh.fetch_daily("sh689009", "20240102", "20240103", adjust="qfq")
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out.iloc[1]["close"]), 22.0, places=2)

    def test_raw_adjust_slices_range(self):
        def fake_get(url, timeout=15.0):
            if "hisdata_klc2" in url:
                return "hist"
            if "ShareAmount" in url:
                return "var KKE_ShareAmount_sh600000=(null);"
            raise AssertionError(url)

        with patch.object(sh, "_get_text", side_effect=fake_get), \
             patch.object(sh, "parse_hist_js", return_value=self._hist()):
            out = sh.fetch_daily("sh600000", "20240103", "20240103", adjust="")
        self.assertEqual(len(out), 1)
        self.assertEqual(str(out.iloc[0]["date"])[:10], "2024-01-03")

    def test_network_error_propagates(self):
        with patch.object(sh, "_get_text", side_effect=ConnectionError("boom")):
            with self.assertRaises(ConnectionError):
                sh.fetch_daily("sh600000", "20240102", "20240103", adjust="qfq")


if __name__ == "__main__":
    unittest.main()
