"""ETF-FLOW-TOPIC M1 纯逻辑单测：池/存储/指标/评分/概览/解析/刷新编排。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from config import settings
from core.etf_flow_metrics import (METRICS, SIGNAL_V1, SIGNAL_V2, SIGNAL_V3,
                                   available_overview_dates, compute_overview,
                                   get_metric, metric_registry_snapshot,
                                   resolve_history_date, score_signal_v1,
                                   score_signal_v2, score_signal_v3)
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
        # 历史回看 B：默认 120 交易日；旧默认 45 自动迁移
        self.assertEqual(EtfFlowFilterState().lookback_days, 120)
        self.assertEqual(EtfFlowFilterState.from_dict({"lookback_days": 45}).lookback_days, 120)
        self.assertEqual(EtfFlowFilterState.from_dict({"lookback_days": 200}).lookback_days, 200)
        # 评分 v3：默认七态；旧偏好 v1/v2 自动迁移
        self.assertEqual(EtfFlowFilterState().signal_version, "signal_v3")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "signal_v1"}).signal_version, "signal_v3")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "signal_v2"}).signal_version, "signal_v3")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "bad"}).signal_version, "signal_v3")

    def test_metric_registry(self):
        self.assertIn("volume_ratio_20d", METRICS)
        self.assertIsNotNone(get_metric("signal_score"))
        self.assertIsNone(get_metric("nope"))
        snap = metric_registry_snapshot()
        self.assertTrue(any(x["id"] == "signal_score" for x in snap))

    def test_signal_v2_four_states(self):
        # 1) 大额净赎回：必须识别为离场（对应用户截图场景）
        exit_sig = score_signal_v2(
            vol_ratio=3.46, f_ratio=-0.719, p20_ratio=0.43,
            persistence=0, breadth=0.0, weighted_pct=-0.40,
            outflow_persistence=5, outflow_breadth=1.0,
        )
        self.assertEqual(exit_sig["state"], "exit")
        self.assertIn("疑似离场", exit_sig["verdict"])
        self.assertGreaterEqual(exit_sig["score"], 60.0)
        self.assertLessEqual(exit_sig["score"], 75.0)
        self.assertIn("no_20d_outflow", exit_sig["caps"])

        # 2) 持续赎回：离场强信号
        strong_exit = score_signal_v2(
            vol_ratio=2.0, f_ratio=-0.08, p20_ratio=-0.10,
            persistence=0, breadth=0.0, weighted_pct=-2.0,
            outflow_persistence=5, outflow_breadth=1.0,
        )
        self.assertEqual(strong_exit["state"], "exit")
        self.assertGreaterEqual(strong_exit["score"], 80.0)

        # 3) 放量 + 份额净变化很小 + 振幅大：腾挪/做T
        turn = score_signal_v2(
            vol_ratio=2.0, f_ratio=0.005, p20_ratio=0.01,
            persistence=0, breadth=0.4, weighted_pct=0.1,
            outflow_persistence=0, outflow_breadth=0.3,
            amplitude_pct=2.2, active_ratio=0.01,
        )
        self.assertEqual(turn["state"], "turnover")
        self.assertIn("腾挪", turn["verdict"])
        self.assertGreaterEqual(turn["score"], 60.0)

        # 4) 放量 + 真实净申购：进场
        entry = score_signal_v2(
            vol_ratio=2.2, f_ratio=0.08, p20_ratio=0.12,
            persistence=4, breadth=0.8, weighted_pct=-1.0,
            outflow_persistence=0, outflow_breadth=0.1,
        )
        self.assertEqual(entry["state"], "entry")
        self.assertIn("疑似进场", entry["verdict"])
        self.assertGreater(entry["entry_score"], entry["exit_score"])

        # 5) 无方向、无放量、无振幅：中性
        quiet = score_signal_v2(
            vol_ratio=0.6, f_ratio=0.0, p20_ratio=0.0,
            persistence=0, breadth=0.0, weighted_pct=0.2,
            amplitude_pct=0.2, active_ratio=0.01,
        )
        self.assertEqual(quiet["state"], "neutral")
        self.assertLessEqual(quiet["score"], 35.0)

    def test_signal_v3_seven_states(self):
        # 1) 明确离场：中等门槛下大额赎回直接进 88+
        exit_sig = score_signal_v3(
            vol_ratio=3.46, f_ratio=-0.719, p20_ratio=0.43,
            persistence=0, breadth=0.0, weighted_pct=-0.40,
            outflow_persistence=5, outflow_breadth=1.0,
        )
        self.assertEqual(exit_sig["state"], "exit_strong")
        self.assertIn("明确离场", exit_sig["verdict"])
        self.assertGreaterEqual(exit_sig["score"], 88.0)

        # 2) 明确进场：放量 + 大比例净申购 + 广度
        entry_sig = score_signal_v3(
            vol_ratio=2.2, f_ratio=0.08, p20_ratio=0.12,
            persistence=4, breadth=0.8, weighted_pct=-1.0,
            outflow_persistence=0, outflow_breadth=0.1,
        )
        self.assertEqual(entry_sig["state"], "entry_strong")
        self.assertIn("明确进场", entry_sig["verdict"])
        self.assertGreaterEqual(entry_sig["score"], 88.0)

        # 高份额、高广度但当日未放量的明显日，仍应算明确进场
        flow_strong = score_signal_v3(
            vol_ratio=1.08, f_ratio=0.704, p20_ratio=0.20,
            persistence=3, breadth=0.75, weighted_pct=-0.2,
        )
        self.assertEqual(flow_strong["state"], "entry_strong")

        # 3) 疑似离场：有放量但不够强
        watch = score_signal_v3(
            vol_ratio=1.5, f_ratio=-0.04, p20_ratio=-0.01,
            persistence=0, breadth=0.0, weighted_pct=-0.3,
            outflow_persistence=2, outflow_breadth=0.3,
        )
        self.assertEqual(watch["state"], "exit_watch")
        self.assertIn("疑似离场", watch["verdict"])
        self.assertTrue(58.0 <= watch["score"] <= 87.0)

        # 4) 腾挪/做T：份额净变化小 + 放量 + 振幅
        turn = score_signal_v3(
            vol_ratio=1.8, f_ratio=0.01, p20_ratio=0.0,
            persistence=0, breadth=0.0, weighted_pct=0.1,
            amplitude_pct=1.2, active_ratio=0.01,
        )
        self.assertEqual(turn["state"], "turnover")
        self.assertIn("腾挪", turn["verdict"])
        self.assertGreaterEqual(turn["score"], 60.0)

        # 5) 低置信腾挪：无振幅但有主动对冲
        turn_low = score_signal_v3(
            vol_ratio=1.8, f_ratio=0.01, p20_ratio=0.0,
            persistence=0, breadth=0.0, weighted_pct=0.0,
            amplitude_pct=None, active_ratio=0.01,
        )
        self.assertEqual(turn_low["state"], "turnover")
        self.assertIn("turnover_low_conf", turn_low["caps"])

        # 6) 高份额变动但当日不放量：也应进入疑似，避免被 gray 吞掉
        sudden_exit = score_signal_v3(
            vol_ratio=0.9, f_ratio=-0.17, p20_ratio=-0.01,
            persistence=0, breadth=0.15, weighted_pct=-0.3,
            outflow_persistence=3, outflow_breadth=0.80,
        )
        self.assertEqual(sudden_exit["state"], "exit_watch")
        self.assertIn("疑似离场", sudden_exit["verdict"])

        # 7) 成分申赎方向混杂 + 放量 + 振幅：腾挪/做T
        mixed = score_signal_v3(
            vol_ratio=1.52, f_ratio=0.18, p20_ratio=0.01,
            persistence=0, breadth=0.60, weighted_pct=0.0,
            outflow_breadth=0.40, amplitude_pct=2.26,
        )
        self.assertEqual(mixed["state"], "turnover")
        self.assertIn("腾挪", mixed["verdict"])

        # 8) 一侧广度明显不足：即使 F 很大，也不算腾挪，应保留疑似离场
        one_sided_exit = score_signal_v3(
            vol_ratio=1.22, f_ratio=-0.223, p20_ratio=0.0,
            persistence=0, breadth=0.15, weighted_pct=-0.2,
            outflow_breadth=0.80, amplitude_pct=4.95,
        )
        self.assertEqual(one_sided_exit["state"], "exit_watch")

        # 9) 常规申赎：有申赎但缺乏放量/广度
        normal = score_signal_v3(
            vol_ratio=1.1, f_ratio=0.015, p20_ratio=0.01,
            persistence=1, breadth=0.2, weighted_pct=0.0,
        )
        self.assertEqual(normal["state"], "normal")
        self.assertLessEqual(normal["score"], 55.0)

        # 7) 中性：无方向
        neutral = score_signal_v3(
            vol_ratio=0.6, f_ratio=0.0, p20_ratio=0.0,
            persistence=0, breadth=0.0, weighted_pct=0.2,
        )
        self.assertEqual(neutral["state"], "neutral")
        self.assertLessEqual(neutral["score"], 24.0)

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
        self.assertIn("强信号", sig["verdict"])
        self.assertEqual(len(ov["rank_volume"]), 2)
        self.assertEqual(ov["rank_volume"][0]["symbol"], "510300")
        self.assertEqual(len(ov["rank_flow"]), 2)
        self.assertEqual(len(ov["items"]), 3)
        ext = [x for x in ov["items"] if x["symbol"] == "588000"][0]
        self.assertEqual(ext["group"], "extended")
        self.assertEqual(ext["net_subscription_yi"], 0.0)  # 份额不变 = 0，不是缺失
        # extended 不参与核心评分与榜单
        self.assertNotIn("588000", [x["symbol"] for x in ov["rank_flow"]])

    def test_overview_v3_state_and_amplitude(self):
        pool, daily, shares, quotes = self._build()
        daily_hl = {}
        for code, df in daily.items():
            df2 = df.copy()
            df2["high"] = df2["close"] * 1.01
            df2["low"] = df2["close"] * 0.99
            daily_hl[code] = df2
        ov = compute_overview(pool, daily_hl, shares, quotes)
        sig = ov["signal"]
        self.assertEqual(sig["rule_version"], "signal_v3")
        self.assertEqual(sig["state"], "entry_strong")
        self.assertIn("明确进场", sig["verdict"])
        self.assertGreaterEqual(sig["score"], 88.0)
        self.assertIsNotNone(ov["summary"]["avg_amplitude_pct"])
        self.assertGreater(ov["summary"]["avg_amplitude_pct"], 0)
        self.assertIn("outflow_persistence", ov["summary"])
        self.assertIn("breadth_outflow", ov["summary"])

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

    def test_history_available_dates_and_backward_only_resolve(self):
        pool, daily, shares, _quotes = self._build()
        dates = available_overview_dates(pool, daily, shares)
        self.assertTrue(dates)
        self.assertEqual(dates, sorted(dates))
        self.assertNotIn("2026-11-03", dates)  # 无前一份额，不能作为可回看日
        self.assertEqual(dates[-1], "2026-11-23")
        self.assertEqual(resolve_history_date("2026-11-23", dates), "2026-11-23")
        # 只向前回退：可用日之间的空隙回退到更早的可用日，绝不向后取
        sparse = ["2026-11-10", "2026-11-12"]
        self.assertEqual(resolve_history_date("2026-11-11", sparse), "2026-11-10")
        self.assertEqual(resolve_history_date("2026-11-12", sparse), "2026-11-12")
        self.assertIsNone(resolve_history_date("2026-11-09", sparse))
        self.assertEqual(resolve_history_date("2026-11-30", dates), dates[-1])
        self.assertIsNone(resolve_history_date("2026-11-01", dates))
        # 深交所时滞：11-23 覆盖率不足，可用日最后为 11-22
        pool_lag, daily_lag, shares_lag, _ = self._build(lag_szse=True)
        dates_lag = available_overview_dates(pool_lag, daily_lag, shares_lag)
        self.assertEqual(dates_lag[-1], "2026-11-22")

    def test_history_as_of_no_future_leak_and_backward_snap(self):
        pool, daily, shares, quotes = self._build()
        ov = compute_overview(pool, daily, shares, quotes, as_of_date="2026-11-20")
        self.assertTrue(ov["ok"])
        self.assertTrue(ov["is_history"])
        self.assertEqual(ov["requested_date"], "2026-11-20")
        self.assertEqual(ov["target_date"], "2026-11-20")
        # 未来行情（quotes 日期 11-23）不得用于历史日
        self.assertIsNone(ov["summary"]["active_net_buy_yi"])
        self.assertTrue(any("历史回看" in n and "不使用未来数据" in n for n in ov["notes"]))
        for it in ov["items"]:
            if it.get("latest_share_date"):
                self.assertLessEqual(it["latest_share_date"], "2026-11-20")
        # 修改 11-20 之后的份额/净值，不得影响 11-20 的历史回看结果
        shares_future = {k: v.copy() for k, v in shares.items()}
        for code, df in shares_future.items():
            mask = df["date"] > "2026-11-20"
            df.loc[mask, "shares"] = df.loc[mask, "shares"] * 9.0
            df.loc[mask, "nav"] = 99.0
        ov2 = compute_overview(pool, daily, shares_future, quotes, as_of_date="2026-11-20")
        self.assertEqual(ov["signal"]["score"], ov2["signal"]["score"])
        self.assertEqual(ov["summary"]["net_subscription_yi"],
                         ov2["summary"]["net_subscription_yi"])
        self.assertEqual([it["shares_yi"] for it in ov["items"]],
                         [it["shares_yi"] for it in ov2["items"]])
        # 非交易日/无数据日：只向前回退（11-23 在深交所时滞下回退到 11-22）
        pool_lag, daily_lag, shares_lag, quotes_lag = self._build(lag_szse=True)
        ov3 = compute_overview(pool_lag, daily_lag, shares_lag, quotes_lag,
                               as_of_date="2026-11-23")
        self.assertTrue(ov3["ok"])
        self.assertEqual(ov3["requested_date"], "2026-11-23")
        self.assertEqual(ov3["target_date"], "2026-11-22")
        self.assertTrue(any("向前回退" in n for n in ov3["notes"]))
        # 早于所有可用日：明确无数据，不往后借数据
        ov4 = compute_overview(pool, daily, shares, quotes, as_of_date="2026-11-01")
        self.assertFalse(ov4["ok"])
        self.assertTrue(ov4["is_history"])
        self.assertEqual(ov4["target_date"], "")
        self.assertTrue(any("暂无足够历史数据" in n for n in ov4["notes"]))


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
        from data.etf_flow_service import (load_cached_overview,
                                           load_pool_overview_and_meta,
                                           refresh_pool)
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
            self.assertEqual(ov["signal"]["state"], "normal")
            receipts = load_source_receipts()
            self.assertEqual(receipts["sse_share"]["status"], "ok")
            self.assertEqual(receipts["tencent_quote"]["rows"], 1)
            # 历史回看：服务层返回可回看日 + 按所选日计算
            meta = load_pool_overview_and_meta(pool=pool, as_of_date=dates[-2])
            self.assertEqual(meta["history_dates"][-1], dates[-1])
            self.assertIn(dates[-1], meta["trading_dates"])
            self.assertNotIn(dates[0], meta["history_dates"])
            hist = meta["overview"]
            self.assertTrue(hist["ok"])
            self.assertTrue(hist["is_history"])
            self.assertEqual(hist["target_date"], dates[-2])
            self.assertIsNone(hist["summary"]["active_net_buy_yi"])
            self.assertTrue(any("历史回看" in n for n in hist["notes"]))

    def test_backfill_history_merges_and_refresh_preserves_older(self):
        from data.etf_flow_feed import EtfFlowCancelled
        from data.etf_flow_service import (available_history_dates,
                                           backfill_history,
                                           load_cached_overview,
                                           refresh_pool)
        from data.market_db import get_lake
        ds = [d.strftime("%Y-%m-%d")
              for d in pd.bdate_range("2026-01-05", periods=65)]
        lake = get_lake()
        daily = pd.DataFrame({
            "date": ds,
            "open": [4.0] * len(ds), "high": [4.1] * len(ds),
            "low": [3.9] * len(ds), "close": [4.0] * len(ds),
            "volume": [1e8] * len(ds), "symbol": ["510300"] * len(ds),
            "amount": [100e8] * len(ds), "pct": [0.0] * len(ds),
        })
        self.assertTrue(lake.save_data("etf_daily", "510300", daily))
        recent = ds[-25:]
        local_shares = pd.DataFrame({
            "date": recent,
            "shares": [200e8 + i * 1e8 for i in range(len(recent))],
            "nav": [4.0] * len(recent),
            "nav_source": ["eastmoney"] * len(recent),
            "shares_source": ["sse"] * len(recent),
            "fetched_at": ["2026-12-15 20:00:00"] * len(recent),
        })
        self.assertTrue(lake.save_data("etf_share_daily", "510300", local_shares))
        pool = [{"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
                 "group": "core", "enabled": True}]
        target = ds[20]  # 早于本地份额缓存；日线已覆盖
        seen = {}

        def fake_sse(dates, codes, progress_cb=None, cancel_cb=None):
            seen["sse_dates"] = list(dates)
            return ({d: {"510300": 100e8 + i * 1e8}
                     for i, d in enumerate(dates)}, [])

        def fake_nav(codes, start_date, end_date, progress_cb=None, cancel_cb=None):
            ds_range = [d for d in ds if start_date <= d <= end_date]
            return ({"510300": {d: 4.0 for d in ds_range}}, [])

        def fake_daily(_code):
            raise AssertionError("本地日线已覆盖，不应再抓日线")

        with mock.patch("data.etf_flow_service.fetch_sse_shares", side_effect=fake_sse), \
                mock.patch("data.etf_flow_service.fetch_szse_shares",
                           return_value=({}, [])), \
                mock.patch("data.etf_flow_service.fetch_etf_nav", side_effect=fake_nav), \
                mock.patch("data.etf_flow_service.fetch_etf_daily_adjusted",
                           side_effect=fake_daily):
            res = backfill_history(pool=pool, target_date=target, lookback=45)
            self.assertTrue(res["ok"])
            self.assertEqual(res["target_date"], target)
            self.assertEqual(res["share_ok"], 1)
            self.assertIn(target, seen["sse_dates"])
            merged = lake.load_data("etf_share_daily", "510300")
            dates_after = [str(x)[:10] for x in merged["date"].tolist()]
            self.assertIn(target, dates_after)
            self.assertIn(ds[-1], dates_after)  # 原有较新历史未被覆盖丢失
            self.assertGreater(len(dates_after), len(recent))
            hist = load_cached_overview(pool=pool, as_of_date=target)
            self.assertTrue(hist["ok"])
            self.assertTrue(hist["is_history"])
            self.assertEqual(hist["target_date"], target)
            dates_avail = available_history_dates(pool)
            self.assertIn(target, dates_avail)
            self.assertIn(ds[-1], dates_avail)

            # 之后刷新最近 15 日，不得抹掉已回补的更早历史
            with mock.patch("data.etf_flow_service.fetch_tencent_quotes",
                            return_value={}):
                res2 = refresh_pool(pool=pool, lookback=15)
            self.assertEqual(res2["share_ok"], 1)
            after_refresh = lake.load_data("etf_share_daily", "510300")
            dates2 = [str(x)[:10] for x in after_refresh["date"].tolist()]
            self.assertIn(target, dates2)
            self.assertIn(ds[-1], dates2)
            # 取消回补
            with self.assertRaises(EtfFlowCancelled):
                backfill_history(pool=pool, target_date=target,
                                 cancel_cb=lambda: True)


if __name__ == "__main__":
    unittest.main()
