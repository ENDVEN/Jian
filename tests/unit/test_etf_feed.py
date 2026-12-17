import os
import unittest
from datetime import date
from unittest.mock import patch

import pandas as pd

from data import akshare_feed as af
from data.sync_service import (DAILY_ZONES, MarketSyncService, ThrottlePolicy,
                               ZONE_ETF)


class _MemLake:
    def __init__(self, store=None):
        self.store = dict(store or {})
        self.meta = {}

    def load_data(self, zone, key):
        return self.store.get((zone, key), pd.DataFrame())

    def save_data(self, zone, key, df):
        self.store[(zone, key)] = df
        return True

    def save_etf_adjust_meta(self, symbol, meta):
        self.meta[symbol] = dict(meta)
        return True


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
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.object(af.ak, "fund_etf_hist_sina",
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
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.object(af.ak, "fund_etf_hist_sina",
                          return_value=_etf_frame()) as fund, \
             patch.object(af.ak, "stock_zh_a_daily") as stock:
            got = af.AkShareFeed.fetch_daily_auto("510300")
        self.assertEqual(len(got), 2)
        fund.assert_called_once_with(symbol="sh510300")
        stock.assert_not_called()

    def test_etf_volume_amount_mismatch_is_rejected(self):
        bad = _etf_frame()
        bad["amount"] = bad["amount"] * 100.0       # 模拟 100× 单位错误
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.object(af.ak, "fund_etf_hist_sina", return_value=bad):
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

    def test_short_history_lof_single_outlier_is_kept(self):
        # ★2.42：新上市 LOF（158052 实测 44 行仅 1 行 2026-11-27 振幅日偏差 6.4%）
        # 曾因 bad_ratio 1/44=2.3% > 1% 被整表拒写 → 4 次重试 → 熔断；现在静默保留。
        n = 44
        df = pd.DataFrame({
            "close": [0.98] * n, "volume": [1000000.0] * n,
            "amount": [980000.0] * n,
        })
        df.loc[30, "amount"] = 900000.0     # 单行偏差约 8.9% > 5%，但仅 1/44
        self.assertTrue(af.AkShareFeed._etf_volume_amount_ok(df, "158052"))

    def test_high_amplitude_days_pass_silently_via_vwap_range(self):
        # ★2.42 二次收口：高振幅日 close 与 VWAP 天然可差 >5%（非数据错误），
        # 不能逐只打 WARNING；VWAP 仍在 [low, high] 内即应静默保留。
        n = 10
        df = pd.DataFrame({
            "close": [1.0] * n, "high": [1.01] * n, "low": [0.99] * n,
            "volume": [1000.0] * n, "amount": [1000.0] * n,
        })
        # 4/10 行模拟高振幅日：close=1.0, low=0.88, VWAP=0.94（在区间内），close×volume 偏高 6.4%
        for i in range(4):
            df.loc[i, ["high", "low", "amount"]] = [1.0, 0.88, 940.0]
        with self.assertNoLogs("root", level="WARNING"):
            self.assertTrue(af.AkShareFeed._etf_volume_amount_ok(df, "159069"))

    def test_vwap_out_of_daily_range_is_rejected(self):
        # 单位错（volume 变成「手」/少 100 倍）：VWAP 变成 100×，越出 [low, high] ⇒ 拒写
        n = 40
        df = pd.DataFrame({
            "close": [1.0] * n, "high": [1.01] * n, "low": [0.99] * n,
            "volume": [1000.0] * n, "amount": [1000.0] * n,
        })
        df.loc[:9, "volume"] = 10.0         # 10/40 = 25% 行 VWAP=100 越界
        with self.assertLogs("root", level="WARNING"):
            self.assertFalse(af.AkShareFeed._etf_volume_amount_ok(df, "159069"))

    def test_volume_amount_high_bad_ratio_is_rejected(self):
        # 异常行占比 > 20% ⇒ 仍判单位/口径异常拒写（保护分段单位错）
        n = 44
        df = pd.DataFrame({
            "close": [1.0] * n, "volume": [100.0] * n,
            "amount": [100.0] * n,
        })
        df.loc[:11, "amount"] = 10.0        # 12/44 = 27% 异常
        self.assertFalse(af.AkShareFeed._etf_volume_amount_ok(df, "158052"))

    def test_18_prefix_maps_to_sz_and_fetches(self):
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.object(af.ak, "fund_etf_hist_sina",
                          return_value=_etf_frame()) as fund:
            got = af.AkShareFeed.fetch_etf_daily("180101")
        self.assertEqual(len(got), 2)
        fund.assert_called_once_with(symbol="sz180101")
        self.assertEqual(af.AkShareFeed._to_sina_stock_symbol("180101"), "sz180101")

    def test_53_55_prefix_etfs_are_funds_and_fetch_via_sina(self):
        # ★2.42：新浪基金名册里的 530xxx / 551xxx 共 26 只曾因前缀白名单缺失
        # 被判成非基金 → 静默 no_data；实测 fund_etf_hist_sina 可取数（sh530000/sh551030）。
        for code, sina in (("530000", "sh530000"), ("551030", "sh551030")):
            self.assertEqual(af.AkShareFeed._to_sina_stock_symbol(code), sina)
            with patch.object(af, "ensure_js_engine", return_value=True), \
                 patch.object(af.ak, "fund_etf_hist_sina",
                              return_value=_etf_frame()) as fund:
                got = af.AkShareFeed.fetch_etf_daily(code)
            self.assertEqual(len(got), 2)
            fund.assert_called_once_with(symbol=sina)
            with patch.object(af, "ensure_js_engine", return_value=True), \
                 patch.object(af.ak, "fund_etf_hist_sina",
                              return_value=_etf_frame()), \
                 patch.object(af.ak, "stock_zh_a_daily") as stock:
                got2 = af.AkShareFeed.fetch_daily_auto(code)
            self.assertEqual(len(got2), 2)
            stock.assert_not_called()

    def test_amount_is_numeric(self):
        frame = _etf_frame()
        frame["amount"] = ["4000.0", "8200.0"]
        with patch.object(af, "ensure_js_engine", return_value=True), \
             patch.object(af.ak, "fund_etf_hist_sina", return_value=frame):
            got = af.AkShareFeed.fetch_etf_daily("510300")
        self.assertTrue(pd.api.types.is_numeric_dtype(got["amount"]))

    def test_early_empty_clears_stale_error_text(self):
        af.note_fetch_error("stale error from other path")
        self.assertTrue(af.AkShareFeed.fetch_etf_daily("600000").empty)
        self.assertEqual(af.last_fetch_error(), "")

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

    def test_quality_gate_errors_classify_as_data_quality(self):
        from data.sync_service import _classify_error
        self.assertEqual(_classify_error("ETF质量: high < low"),
                         "data_quality")
        self.assertEqual(_classify_error("ETF成交量与成交额不匹配（疑似单位错误）"),
                         "data_quality")
        self.assertEqual(_classify_error("ProxyError: connection refused"),
                         "proxy")

    def test_quality_gate_rejection_not_retried(self):
        # ★2.42：质量闸门拒收是确定性数据问题：只打一次请求、归 data_quality、不重试
        class _QualitySvc(MarketSyncService):
            def __init__(self):
                object.__new__(MarketSyncService)
                self.lake = _MemLake()
                self.calls = 0

            def _fetch(self, symbol, zone, start, period=None):  # noqa: N802
                self.calls += 1
                af.note_fetch_error("ETF成交量与成交额不匹配（疑似单位错误）")
                return pd.DataFrame()

        svc = _QualitySvc()
        with patch.dict(os.environ, {"JIAN_CATALOG": "0"}):
            rep = svc.refresh_one(
                "158052", zone=ZONE_ETF, force_full=True,
                policy=ThrottlePolicy(interval=0.0, jitter=0.0, max_retries=3),
                sleep_fn=lambda _s: None)
        self.assertEqual(svc.calls, 1)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["reason"], "data_quality")
        self.assertIn("成交量", rep["message"])

    def test_fund_code_auto_routes_to_etf_zone_and_skips_fresh(self):
        # ★2.42：股票分区误投基金代码 ⇒ 实际走 etf_daily 落盘；本地已最新时尊重 skip_fresh
        old = _etf_frame()
        old["date"] = pd.to_datetime(["2026-12-15", "2026-12-16"])

        class _RouteSvc(MarketSyncService):
            def __init__(self, store=None):
                object.__new__(MarketSyncService)
                self.lake = _MemLake(store or {})
                self.calls = []
                self.rows = old.copy()

            def _fetch(self, symbol, zone, start, period=None):  # noqa: N802
                self.calls.append(zone)
                out = self.rows.copy()
                out.attrs["etf_adjust"] = {"adjust": "qfq", "reason": "no_dividends"}
                return out

        # ① 本地已最新（expected_latest=2026-12-16）⇒ skip_fresh 直接跳过、不发请求
        svc = _RouteSvc({(ZONE_ETF, "510300"): old})
        with patch.dict(os.environ, {"JIAN_CATALOG": "0"}):
            rep = svc.refresh_one(
                "510300", zone="kline_daily", force_full=False,
                policy=ThrottlePolicy(interval=0.0, jitter=0.0, skip_fresh=True,
                                      expected_latest=date(2026, 12, 16)))
        self.assertTrue(rep["ok"])
        self.assertTrue(rep.get("skipped"))
        self.assertEqual(rep["reason"], "fresh")
        self.assertEqual(svc.calls, [])

        # ② 强制全量 + 股票分区 ⇒ 自动分流到 etf_daily 落盘，不写股票分区
        svc2 = _RouteSvc()
        with patch.dict(os.environ, {"JIAN_CATALOG": "0"}):
            rep2 = svc2.refresh_one(
                "510300", zone="kline_daily", force_full=True,
                policy=ThrottlePolicy(interval=0.0, jitter=0.0))
        self.assertTrue(rep2["ok"])
        self.assertEqual(svc2.calls, [ZONE_ETF])
        self.assertIn((ZONE_ETF, "510300"), svc2.lake.store)
        self.assertNotIn(("kline_daily", "510300"), svc2.lake.store)

    def test_catalog_record_marks_etf_asset_type(self):
        from data.sync_service import _catalog_record
        recorded = {}

        class _FakeCatalog:
            def record(self, dataset, symbol, **kw):
                recorded.update(dataset=dataset, symbol=symbol, **kw)

        with patch.dict(os.environ, {"JIAN_CATALOG": "1"}), \
             patch("data.catalog.Catalog", _FakeCatalog):
            _catalog_record("510300", ZONE_ETF, _etf_frame())
        self.assertEqual(recorded.get("dataset"), "etf_daily")
        self.assertEqual(recorded.get("symbol"), "510300")
        self.assertEqual(recorded.get("asset_type"), "etf")
        self.assertEqual(recorded.get("rows"), 2)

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
