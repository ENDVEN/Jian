"""ETF-FLOW-TOPIC M1 纯逻辑单测：池/存储/指标/评分/概览/解析/刷新编排。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from config import settings
from core.etf_flow_metrics import (METRICS, SIGNAL_V1, compute_overview,
                                   get_metric, metric_registry_snapshot,
                                   score_signal_v1)
from core.etf_flow_state import EtfFlowFilterState
from data.etf_flow_contracts import (DEFAULT_POOL, default_pool,
                                     normalize_pool)
from data.etf_flow_feed import (parse_nav_payload, parse_sse_payload,
                                parse_szse_frame, parse_tencent_quotes)
from data.etf_flow_store import (load_pool, load_quotes, load_source_receipts,
                                 reset_default_pool, save_pool, save_quotes,
                                 save_source_receipts)


def _daily_frame(dates, amounts, closes, pct=None):
    return pd.DataFrame({
        "date": dates,
        "close": closes,
        "amount": amounts,
        "pct": pct if pct is not None else [0.0] * len(dates),
    })


def _share_frame(dates, shares, navs=None, nav_source="eastmoney"):
    return pd.DataFrame({
        "date": dates,
        "shares": shares,
        "nav": navs if navs is not None else [1.0] * len(dates),
        "nav_source": [nav_source if n is not None else "" for n in
                       (navs if navs is not None else [1.0] * len(dates))],
        "shares_source": ["sse"] * len(dates),
    })


class TestPoolAndStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_etf_flow_")
        self._old = settings.USER_DATA_DIR
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_default_pool_20_core_4_extended(self):
        rows = default_pool()
        self.assertEqual(len(rows), 24)
        self.assertEqual(sum(1 for r in rows if r["group"] == "core"), 20)
        self.assertEqual(sum(1 for r in rows if r["group"] == "extended"), 4)
        self.assertEqual(len({r["symbol"] for r in rows}), 24)
        self.assertEqual(rows[0]["symbol"], "510300")
        self.assertEqual(rows[-1]["symbol"], "159339")
        # 默认池独立副本，可编辑不污染常量
        rows[0]["name"] = "x"
        self.assertNotEqual(DEFAULT_POOL[0]["name"], "x")

    def test_normalize_pool_filters_bad_and_dedupes(self):
        out = normalize_pool([
            {"symbol": "510300", "name": "A", "index": "沪深300", "group": "core"},
            {"symbol": "510300", "name": "重复", "group": "extended"},
            {"symbol": "ABC", "name": "坏", "group": "core"},
            {"symbol": "159915", "group": "weird"},
        ])
        self.assertEqual([r["symbol"] for r in out], ["510300", "159915"])
        self.assertEqual(out[1]["group"], "user")
        self.assertEqual(out[1]["name"], "159915")

    def test_store_roundtrip_and_defaults(self):
        self.assertEqual(len(load_pool()), 24)
        custom = [{"symbol": "510300", "name": "沪深300", "index": "沪深300",
                   "group": "core"}]
        self.assertTrue(save_pool(custom))
        self.assertEqual([r["symbol"] for r in load_pool()], ["510300"])
        self.assertEqual(len(reset_default_pool()), 24)
        self.assertEqual(load_source_receipts(), {})
        self.assertTrue(save_source_receipts({"sse_share": {"status": "ok"}}))
        self.assertEqual(load_source_receipts()["sse_share"]["status"], "ok")
        self.assertTrue(save_quotes({"quotes": {"510300": {"price": 4.0}}}))
        self.assertEqual(load_quotes()["quotes"]["510300"]["price"], 4.0)


class TestStateAndRegistry(unittest.TestCase):
    def test_state_roundtrip_and_clamp(self):
        st = EtfFlowFilterState.from_dict({
            "start_date": "2026-01-01", "end_date": "2026-12-15",
            "codes": ["510300", " 159915 "], "pool_groups": ["core", "bad"],
            "flow_caliber": "weird", "lookback_days": 5,
        })
        self.assertEqual(st.codes, ("510300", "159915"))
        self.assertEqual(st.pool_groups, ("core",))
        self.assertEqual(st.flow_caliber, "share_subscription")
        self.assertEqual(st.lookback_days, 20)
        self.assertEqual(EtfFlowFilterState.from_dict(st.to_dict()).to_dict(),
                         st.to_dict())

    def test_metric_registry(self):
        self.assertIn("volume_ratio_20d", METRICS)
        self.assertIsNotNone(get_metric("signal_score"))
        self.assertIsNone(get_metric("nope"))
        snap = metric_registry_snapshot()
        self.assertTrue(any(x["id"] == "signal_score" for x in snap))

    def test_view_registry_m1_visible(self):
        from ui.widgets.etf_flow_specs import VIEW_SPECS, view_spec, visible_views
        self.assertEqual([v.id for v in visible_views()],
                         ["overview", "detail", "source"])
        self.assertEqual(len(VIEW_SPECS), 7)
        self.assertIsNotNone(view_spec("history"))
        self.assertIsNone(view_spec("nope"))


class TestSignalV1(unittest.TestCase):
    def test_strong_confluence_gets_bonus_and_high_band(self):
        sig = score_signal_v1(vol_ratio=2.2, f_ratio=0.30, p20_ratio=0.20,
                              persistence=5, breadth=0.9, weighted_pct=-2.0)
        self.assertEqual(sig["verdict"], "强信号")
        self.assertEqual(sig["tone"], "very_strong")
        self.assertGreaterEqual(sig["score"], 90)
        self.assertGreater(sig["bonus"], 0)
        self.assertEqual(sig["components"]["C"], 100.0)
        self.assertEqual(sig["rule_version"], SIGNAL_V1["version"])

    def test_no_flow_cap(self):
        sig = score_signal_v1(vol_ratio=2.5, f_ratio=-0.01, p20_ratio=0.20,
                              persistence=5, breadth=0.0, weighted_pct=-2.0)
        self.assertLessEqual(sig["score"], 35.0)
        self.assertIn("no_flow", sig["caps"])

    def test_no_volume_cap(self):
        sig = score_signal_v1(vol_ratio=0.5, f_ratio=0.20, p20_ratio=0.20,
                              persistence=5, breadth=1.0, weighted_pct=-1.0)
        self.assertLessEqual(sig["score"], 45.0)
        self.assertIn("no_volume", sig["caps"])

    def test_quiet_day_low_band(self):
        sig = score_signal_v1(vol_ratio=0.6, f_ratio=0.0, p20_ratio=0.0,
                              persistence=0, breadth=0.0, weighted_pct=0.2)
        self.assertEqual(sig["verdict"], "无动作")
        self.assertLessEqual(sig["score"], 20.0)


class TestComputeOverview(unittest.TestCase):
    def _build(self, lag_szse=False, active_date="2026-11-23"):
        dates = [f"2026-11-{d:02d}" for d in range(3, 24)]  # 21 天
        target = dates[-1]
        # 两只核心：A=510300(沪) B=159915(深)
        pool = [
            {"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "159915", "name": "创业板ETF", "index": "创业板指",
             "group": "core", "enabled": True},
            {"symbol": "588000", "name": "科创50ETF", "index": "科创50",
             "group": "extended", "enabled": True},
        ]
        amounts_a = [100e8] * 20 + [200e8]
        amounts_b = [50e8] * 20 + [100e8]
        closes = [4.0] * 20 + [4.08]
        pcts = [0.0] * 20 + [-2.0]
        daily = {
            "510300": _daily_frame(dates, amounts_a, closes, pcts),
            "159915": _daily_frame(dates, amounts_b, [2.0] * 21, pcts),
            "588000": _daily_frame(dates, [10e8] * 21, [1.0] * 21),
        }
        # 份额：A 每日 +10 亿份；B 每日 +5 亿份（nav=1）
        sh_a = [100e8 + i * 10e8 for i in range(21)]
        sh_b = [50e8 + i * 5e8 for i in range(21)]
        sh_c = [10e8] * 21
        share_dates_b = dates[:-1] if lag_szse else dates
        shares = {
            "510300": _share_frame(dates, sh_a, [4.0] * 20 + [4.08]),
            "159915": _share_frame(share_dates_b, sh_b[:len(share_dates_b)],
                                   [2.0] * len(share_dates_b)),
            "588000": _share_frame(dates, sh_c, [1.0] * 21),
        }
        quotes = {
            "510300": {"trade_date": active_date, "price": 4.08,
                       "active_net_buy_yi": 9.8},
            "159915": {"trade_date": active_date, "price": 2.0,
                       "active_net_buy_yi": -3.39},
        }
        return pool, daily, shares, quotes

    def test_overview_metrics_and_rankings(self):
        pool, daily, shares, quotes = self._build()
        ov = compute_overview(pool, daily, shares, quotes)
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["target_date"], "2026-11-23")
        sm = ov["summary"]
        self.assertAlmostEqual(sm["total_amount_yi"], 300.0)
        self.assertAlmostEqual(sm["avg20_amount_yi"], 150.0)
        self.assertAlmostEqual(sm["volume_ratio"], 2.0)
        self.assertAlmostEqual(sm["active_net_buy_yi"], 6.41)
        self.assertAlmostEqual(sm["weighted_pct"], -2.0, places=1)
        # 当日净申购：A +10亿份*4.08 + B +5亿份*2.0 = 50.8 亿
        self.assertAlmostEqual(sm["net_subscription_yi"], 50.8, places=1)
        self.assertAlmostEqual(sm["net_subscription_ratio"], 50.8 / 300.0, places=3)
        self.assertEqual(sm["persistence"], 5)
        self.assertAlmostEqual(sm["breadth_flow"], 1.0)
        sig = ov["signal"]
        self.assertIn(sig["verdict"], ("明显动向", "强信号"))
        self.assertEqual(len(ov["rank_volume"]), 2)
        self.assertEqual(ov["rank_volume"][0]["symbol"], "510300")
        self.assertEqual(len(ov["rank_flow"]), 2)
        self.assertEqual(len(ov["items"]), 3)
        ext = [x for x in ov["items"] if x["symbol"] == "588000"][0]
        self.assertEqual(ext["group"], "extended")
        self.assertEqual(ext["net_subscription_yi"], 0.0)  # 份额不变 = 0，不是缺失
        # extended 不参与核心评分与榜单
        self.assertNotIn("588000", [x["symbol"] for x in ov["rank_flow"]])

    def test_szse_lag_uses_common_date_and_note(self):
        pool, daily, shares, quotes = self._build(lag_szse=True)
        # quotes 日期是 2026-11-23，但共同可得日回退到 11-22 -> 不混用
        ov = compute_overview(pool, daily, shares, quotes)
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["target_date"], "2026-11-22")  # 深交所指到 11-22 才两只都有份额
        self.assertIsNone(ov["summary"]["active_net_buy_yi"])
        self.assertTrue(any("共同可得日" in n for n in ov["notes"]))
        # A 最新份额到 11-23，但目标日回退到 11-22（共同可得日）
        a = [x for x in ov["items"] if x["symbol"] == "510300"][0]
        self.assertEqual(a["latest_share_date"], "2026-11-23")
        self.assertEqual(ov["target_date"], "2026-11-22")
        b = [x for x in ov["items"] if x["symbol"] == "159915"][0]
        self.assertEqual(b["latest_share_date"], "2026-11-22")
        self.assertIsNotNone(b["net_subscription_yi"])

    def test_nav_fallback_marks_close_fallback(self):
        pool, daily, shares, quotes = self._build()
        shares["510300"]["nav"] = None
        ov = compute_overview(pool, daily, shares, quotes)
        a = [x for x in ov["items"] if x["symbol"] == "510300"][0]
        self.assertEqual(a["nav_source"], "close_fallback")
        self.assertTrue(any("close_fallback" in n for n in ov["notes"]))

    def test_empty_returns_insufficient(self):
        ov = compute_overview(default_pool(), {}, {}, {})
        self.assertFalse(ov["ok"])
        self.assertEqual(ov["signal"]["verdict"], "数据不足")
        self.assertEqual(ov["items"], [])


class TestParsers(unittest.TestCase):
    def test_parse_tencent_quotes(self):
        txt = ('v_sh510300="1~沪深300ETF~510300~4.065~4.070~4.050~8967281~5688577~3278704~'
               '4.064~15748~~20261215161435~-0.005~-0.12";')
        out = parse_tencent_quotes(txt)
        self.assertIn("510300", out)
        q = out["510300"]
        self.assertAlmostEqual(q["price"], 4.065)
        self.assertAlmostEqual(q["active_net_buy_yi"], 9.80, places=1)
        self.assertEqual(q["trade_date"], "2026-12-15")

    def test_parse_sse_szse_nav(self):
        sse = parse_sse_payload({"result": [
            {"SEC_CODE": "510300", "TOT_VOL": "5993238.77"},
            {"SEC_CODE": "999999", "TOT_VOL": "1"}]}, {"510300"})
        self.assertAlmostEqual(sse["510300"], 59932387700.0, places=0)
        df = pd.DataFrame({"日期": ["2026-12-14"], "基金代码": ["159915"],
                           "基金规模(份)": [62747450000.0]})
        self.assertAlmostEqual(parse_szse_frame(df, {"159915"})["159915"],
                               62747450000.0)
        nav = parse_nav_payload({"Data": {"LSJZList": [
            {"FSRQ": "2026-12-15", "DWJZ": "4.0666"},
            {"FSRQ": "bad", "DWJZ": "x"}]}})
        self.assertEqual(nav, {"2026-12-15": 4.0666})


class TestRefreshService(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_etf_flow_svc_")
        self._old = settings.USER_DATA_DIR
        settings.USER_DATA_DIR = self._tmp.name

    def tearDown(self):
        settings.USER_DATA_DIR = self._old
        self._tmp.cleanup()

    def test_refresh_pool_with_mocked_sources(self):
        from data.etf_flow_service import load_cached_overview, refresh_pool
        dates = [f"2026-12-{d:02d}" for d in range(1, 16)]
        daily = pd.DataFrame({
            "date": pd.to_datetime(dates),
            "open": [4.0] * len(dates), "high": [4.1] * len(dates),
            "low": [3.9] * len(dates), "close": [4.0] * len(dates),
            "volume": [1e8] * len(dates), "symbol": ["510300"] * len(dates),
            "amount": [100e8] * len(dates),
        })
        daily.attrs["etf_adjust"] = {"adjust": "raw", "reason": "test"}
        pool = [{"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
                 "group": "core", "enabled": True}]
        sse = {d: {"510300": 100e8 + i * 1e8} for i, d in enumerate(dates)}
        nav = {"510300": {d: 4.0 for d in dates}}
        quotes = {"510300": {"name": "沪深300ETF", "price": 4.0,
                             "active_net_buy_yi": 1.23, "trade_date": dates[-1]}}
        with mock.patch("data.etf_flow_service.fetch_etf_daily_adjusted",
                        return_value=daily), \
                mock.patch("data.etf_flow_service.fetch_sse_shares",
                           return_value=(sse, [])), \
                mock.patch("data.etf_flow_service.fetch_szse_shares",
                           return_value=({}, [])), \
                mock.patch("data.etf_flow_service.fetch_etf_nav",
                           return_value=(nav, [])), \
                mock.patch("data.etf_flow_service.fetch_tencent_quotes",
                           return_value=quotes):
            res = refresh_pool(pool=pool, lookback=15)
            self.assertEqual(res["share_ok"], 1)
            self.assertEqual(res["daily_ok"], 1)
            ov = load_cached_overview(pool=pool)
            self.assertTrue(ov["ok"])
            self.assertEqual(ov["target_date"], dates[-1])
            self.assertEqual(ov["summary"]["net_subscription_yi"], 4.0)
            receipts = load_source_receipts()
            self.assertEqual(receipts["sse_share"]["status"], "ok")
            self.assertEqual(receipts["tencent_quote"]["rows"], 1)


if __name__ == "__main__":
    unittest.main()
