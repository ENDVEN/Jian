import os
import unittest
from unittest.mock import patch

import pandas as pd

from data import akshare_feed as af
from data.sync_service import (MarketSyncService, ThrottlePolicy, ZONE_KLINE)


class _MemLake:
    def __init__(self, store=None):
        self.store = dict(store or {})

    def load_data(self, zone, key):
        return self.store.get((zone, key), pd.DataFrame())

    def save_data(self, zone, key, df):
        self.store[(zone, key)] = df
        return True


class _Svc(MarketSyncService):
    def __init__(self, *, err="", rows=None, old=None):
        object.__new__(MarketSyncService)
        self.lake = _MemLake(old or {})
        self.calls = 0
        self._err = err
        self._rows = rows

    def _fetch(self, symbol, zone, start, period=None):  # noqa: N802
        self.calls += 1
        af.note_fetch_error(self._err)
        return self._rows.copy() if self._rows is not None else pd.DataFrame()


def _old_frame():
    return pd.DataFrame({
        "date": pd.to_datetime(["2026-12-15"]),
        "open": [10.0], "high": [10.5], "low": [9.5], "close": [10.0],
        "volume": [100.0], "symbol": ["600000"],
    })


class TestRefreshErrorClassification(unittest.TestCase):
    def tearDown(self):
        af.last_fetch_error()

    def _run(self, **kw):
        svc = _Svc(**kw)
        with patch.dict(os.environ, {"JIAN_CATALOG": "0"}):
            rep = svc.refresh_one(
                "600000", zone=ZONE_KLINE, force_full=True,
                policy=ThrottlePolicy(interval=0.0, jitter=0.0, max_retries=1),
                sleep_fn=lambda _s: None)
        return svc, rep

    def test_recorded_proxy_error_is_classified_proxy_and_retried(self):
        svc, rep = self._run(
            err="ProxyError('Unable to connect to proxy', RemoteDisconnected(...))")
        self.assertEqual(svc.calls, 2)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["reason"], "proxy")

    def test_recorded_network_error_is_not_masked_as_no_data(self):
        svc, rep = self._run(err="Remote end closed connection without response")
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["reason"], "network")

    def test_clean_empty_is_no_data_and_not_retried(self):
        svc, rep = self._run(err="")
        self.assertEqual(svc.calls, 1)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["reason"], "no_data")

    def test_incremental_network_error_is_failure_not_skipped(self):
        svc = _Svc(err="Remote end closed connection without response",
                   old={(ZONE_KLINE, "600000"): _old_frame()})
        with patch.dict(os.environ, {"JIAN_CATALOG": "0"}):
            rep = svc.refresh_one(
                "600000", zone=ZONE_KLINE, force_full=False,
                policy=ThrottlePolicy(interval=0.0, jitter=0.0, max_retries=3),
                sleep_fn=lambda _s: None)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep.get("skipped"))
        self.assertEqual(rep["reason"], "network")

    def test_incremental_clean_empty_is_still_no_new(self):
        svc = _Svc(err="", old={(ZONE_KLINE, "600000"): _old_frame()})
        with patch.dict(os.environ, {"JIAN_CATALOG": "0"}):
            rep = svc.refresh_one(
                "600000", zone=ZONE_KLINE, force_full=False,
                policy=ThrottlePolicy(interval=0.0, jitter=0.0, max_retries=3),
                sleep_fn=lambda _s: None)
        self.assertTrue(rep["ok"])
        self.assertTrue(rep.get("skipped"))
        self.assertEqual(rep["reason"], "no_new")


if __name__ == "__main__":
    unittest.main()
