"""ETF-FLOW-TOPIC M1 纯逻辑单测：池/存储/指标/评分/概览/解析/刷新编排。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from config import settings
from core.etf_flow_metrics import (METRICS, SIGNAL_V1, SIGNAL_V2, SIGNAL_V3,
                                   SIGNAL_V4, _frame_rows,
                                   available_overview_dates,
                                   available_view_dates,
                                   build_trend_groups, compute_overview,
                                   compute_structure_series,
                                   compute_trend_series, get_metric,
                                   metric_registry_snapshot,
                                   resolve_history_date, score_signal_v1,
                                   score_signal_v2, score_signal_v3,
                                   score_signal_v4)
from core.etf_flow_state import EtfFlowFilterState
from data.etf_flow_contracts import (DEFAULT_POOL, default_pool,
                                     default_trend_groups, normalize_pool,
                                     normalize_trend_groups)
from data.etf_flow_feed import (parse_eastmoney_fflow, parse_nav_payload,
                                parse_sse_payload, parse_szse_frame,
                                parse_tencent_quotes)
from data.etf_flow_store import (load_pool, load_quotes, load_source_receipts,
                                 load_trend_groups, reset_default_pool,
                                 reset_default_trend_groups, save_pool,
                                 save_quotes, save_source_receipts,
                                 save_trend_groups)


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

    def test_trend_groups_default_normalize_and_store(self):
        groups = load_trend_groups()
        self.assertEqual(len(groups), 4)
        self.assertEqual([g["key"] for g in groups],
                         ["hs300", "zz500", "cyb", "kc50"])
        self.assertEqual(groups[0]["codes"], ["510300", "510310", "510330", "159919"])
        self.assertEqual(groups[0]["color_token"], "chart_1")
        # 归一化：过滤非法/重复代码、重复 key 自动改名、补齐颜色/线型
        clean = normalize_trend_groups([
            {"key": "g", "name": "A", "codes": ["510300", "BAD", "510300"],
             "color_token": "nope", "dash": "nope"},
            {"key": "g", "name": "B", "codes": ["159915"], "color_token": "chart_2"},
        ])
        self.assertEqual(len(clean), 2)
        self.assertEqual(clean[0]["codes"], ["510300"])
        self.assertNotEqual(clean[0]["key"], clean[1]["key"])
        self.assertEqual(clean[0]["color_token"], "chart_1")
        self.assertEqual(clean[0]["dash"], "solid")
        self.assertEqual(clean[1]["color_token"], "chart_2")
        # 可编辑保存 / 读取 / 恢复默认 / 允许保存空列表
        custom = [{"key": "mine", "name": "我的分组",
                   "codes": ["510300", "159915"], "color_token": "chart_3",
                   "dash": "dash"}]
        self.assertTrue(save_trend_groups(custom))
        loaded = load_trend_groups()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["name"], "我的分组")
        self.assertEqual(loaded[0]["codes"], ["510300", "159915"])
        self.assertEqual(loaded[0]["dash"], "dash")
        self.assertEqual(len(reset_default_trend_groups()), 4)
        self.assertTrue(save_trend_groups([]))
        self.assertEqual(load_trend_groups(), [])
        self.assertEqual(len(default_trend_groups()), 4)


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
        # 评分 v4：默认两层模型；旧偏好 v1/v2/v3 自动迁移
        self.assertEqual(EtfFlowFilterState().signal_version, "signal_v4")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "signal_v1"}).signal_version, "signal_v4")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "signal_v2"}).signal_version, "signal_v4")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "signal_v3"}).signal_version, "signal_v4")
        self.assertEqual(EtfFlowFilterState.from_dict(
            {"signal_version": "bad"}).signal_version, "signal_v4")

    def test_metric_registry(self):
        self.assertIn("volume_ratio_20d", METRICS)
        self.assertIsNotNone(get_metric("signal_score"))
        self.assertIn("signal_v4", get_metric("signal_score").note)
        self.assertIsNone(get_metric("nope"))
        snap = metric_registry_snapshot()
        self.assertTrue(any(x["id"] == "signal_score" for x in snap))

    def test_quote_history_and_moneyflow_store(self):
        from data.etf_flow_store import (append_quotes_history,
                                         load_moneyflow_history,
                                         load_quote_history,
                                         merge_moneyflow_history)
        quotes = {"quotes": {"510300": {
            "trade_date": "2026-12-22", "price": 4.032,
            "active_net_buy_yi": 90.66, "amount_yi": 195.6}}}
        self.assertTrue(append_quotes_history(quotes, updated_at="2026-12-22 20:00:00"))
        hist = load_quote_history()
        self.assertIn("2026-12-22", hist)
        self.assertAlmostEqual(hist["2026-12-22"]["510300"]["active_net_buy_yi"], 90.66)
        # 二次归档保留旧日期
        self.assertTrue(append_quotes_history(
            {"510300": {"trade_date": "2026-12-23", "price": 4.1,
                        "active_net_buy_yi": 1.0}}))
        hist2 = load_quote_history()
        self.assertIn("2026-12-22", hist2)
        self.assertIn("2026-12-23", hist2)
        # 资金流合并保留旧日期
        ok, n = merge_moneyflow_history(
            {"510300": {"2026-12-21": {"main_net_yi": -2.33}}},
            fetched_at="2026-12-22 20:00:00")
        self.assertTrue(ok)
        self.assertEqual(n, 1)
        ok2, n2 = merge_moneyflow_history(
            {"510300": {"2026-12-22": {"main_net_yi": -3.76}}})
        self.assertTrue(ok2)
        self.assertEqual(n2, 1)
        mf = load_moneyflow_history()
        self.assertIn("2026-12-21", mf["510300"])
        self.assertIn("2026-12-22", mf["510300"])
        self.assertAlmostEqual(mf["510300"]["2026-12-21"]["main_net_yi"], -2.33)
        self.assertFalse(merge_moneyflow_history({})[0])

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

    def test_signal_v4_two_layer(self):
        # 1) 明确进场：放量 + 大比例净申购 + 广度；连续强度在高位
        strong = score_signal_v4(
            vol_ratio=2.2, f_ratio=0.45, p20_ratio=0.25,
            persistence=4, breadth=0.8, weighted_pct=-1.0,
            outflow_persistence=0, outflow_breadth=0.1,
        )
        self.assertEqual(strong["state"], "entry_strong")
        self.assertIn("明确进场", strong["verdict"])
        self.assertEqual(strong["rule_version"], "signal_v4")
        self.assertGreaterEqual(strong["score"], 70.0)
        self.assertEqual(strong["flags"], [])

        # 2) 高份额但未放量：不冒充疑似进场，单列份额异动待量能确认
        share_only = score_signal_v4(
            vol_ratio=0.7, f_ratio=0.30, p20_ratio=0.20,
            persistence=3, breadth=0.8, weighted_pct=-0.5,
        )
        self.assertEqual(share_only["state"], "entry_watch")
        self.assertIn("share_only", share_only["flags"])
        self.assertIn("份额异动", share_only["verdict"])
        # 同样份额强度下，有放量的疑似应比无放量份额异动更强
        watch_vol = score_signal_v4(
            vol_ratio=1.5, f_ratio=0.12, p20_ratio=0.20,
            persistence=3, breadth=0.6, weighted_pct=-0.5,
        )
        self.assertEqual(watch_vol["state"], "entry_watch")
        self.assertNotIn("share_only", watch_vol["flags"])
        self.assertGreater(watch_vol["score"], share_only["score"])

        # 3) 腾挪不抢疑似：|F|=18% + 成分混杂 + 放量/振幅 → 仍为疑似进场
        mixed = score_signal_v4(
            vol_ratio=1.52, f_ratio=0.18, p20_ratio=0.01,
            persistence=0, breadth=0.60, weighted_pct=0.0,
            outflow_breadth=0.40, amplitude_pct=2.26,
        )
        self.assertEqual(mixed["state"], "entry_watch")
        self.assertNotIn("turnover", mixed["flags"])
        # 低流量 + 放量 + 振幅 → 腾挪；连续强度不再被硬切到 60–85
        turn = score_signal_v4(
            vol_ratio=1.8, f_ratio=0.01, p20_ratio=0.0,
            persistence=0, breadth=0.4, weighted_pct=0.1,
            outflow_breadth=0.3, amplitude_pct=2.2, active_ratio=0.01,
        )
        self.assertEqual(turn["state"], "turnover")
        self.assertIn("腾挪", turn["verdict"])
        self.assertGreater(turn["score"], 50.0)

        # 4) 离场 C 用下跌确认：上涨日的离场 C=0，下跌日 C>0
        up_exit = score_signal_v4(
            vol_ratio=2.0, f_ratio=-0.30, p20_ratio=-0.20,
            persistence=0, breadth=0.0, weighted_pct=2.0,
            outflow_persistence=4, outflow_breadth=0.8,
        )
        down_exit = score_signal_v4(
            vol_ratio=2.0, f_ratio=-0.30, p20_ratio=-0.20,
            persistence=0, breadth=0.0, weighted_pct=-2.0,
            outflow_persistence=4, outflow_breadth=0.8,
        )
        self.assertEqual(up_exit["state"], "exit_strong")
        self.assertEqual(up_exit["components"]["C"], 0.0)
        self.assertGreater(down_exit["components"]["C"], 0.0)
        self.assertGreater(down_exit["score"], up_exit["score"])

        # 5) 20 日背景进入强度：同输入下 20 日方向一致者得分更高
        aligned = score_signal_v4(
            vol_ratio=1.5, f_ratio=0.12, p20_ratio=0.20,
            persistence=2, breadth=0.5, weighted_pct=0.0,
        )
        opposed = score_signal_v4(
            vol_ratio=1.5, f_ratio=0.12, p20_ratio=-0.20,
            persistence=2, breadth=0.5, weighted_pct=0.0,
        )
        self.assertGreater(aligned["score"], opposed["score"])

        # 6) 中性可达：低流量 + 未放量；正常方向有死区（参考 20 日背景）
        neutral = score_signal_v4(
            vol_ratio=0.6, f_ratio=0.01, p20_ratio=0.25,
            persistence=0, breadth=0.3, weighted_pct=0.0,
        )
        self.assertEqual(neutral["state"], "neutral")
        self.assertLessEqual(neutral["score"], 20.0)
        deadband = score_signal_v4(
            vol_ratio=1.1, f_ratio=0.001, p20_ratio=-0.20,
            persistence=0, breadth=0.3, weighted_pct=0.0,
        )
        self.assertEqual(deadband["state"], "normal")
        self.assertEqual(deadband["flow_direction"], "out")
        self.assertIn("常规净赎回", deadband["verdict"])
        self.assertEqual(SIGNAL_V4["version"], "signal_v4")

    def test_view_registry_m1_visible(self):
        from ui.widgets.etf_flow_specs import VIEW_SPECS, view_spec, visible_views
        self.assertEqual([v.id for v in visible_views()],
                         ["overview", "rescue", "trend", "cost", "structure",
                          "detail", "source"])
        self.assertEqual(len(VIEW_SPECS), 7)
        self.assertIsNotNone(view_spec("rescue"))
        self.assertIsNotNone(view_spec("trend"))
        self.assertIsNotNone(view_spec("cost"))
        self.assertIsNotNone(view_spec("structure"))
        self.assertIsNone(view_spec("history"))
        self.assertIsNone(view_spec("valuation"))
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
        self.assertIn("明确进场", sig["verdict"])
        self.assertEqual(len(ov["rank_volume"]), 2)
        self.assertEqual(ov["rank_volume"][0]["symbol"], "510300")
        self.assertEqual(len(ov["rank_flow"]), 2)
        self.assertEqual(ov["rank_flow_kind"], "share")
        self.assertEqual(len(ov["rank_market"]), 2)
        self.assertEqual(ov["rank_market_kind"], "active")
        self.assertEqual(ov["rank_market"][0]["symbol"], "510300")
        self.assertEqual(len(ov["items"]), 3)
        ext = [x for x in ov["items"] if x["symbol"] == "588000"][0]
        self.assertEqual(ext["group"], "extended")
        self.assertEqual(ext["net_subscription_yi"], 0.0)  # 份额不变 = 0，不是缺失
        # extended 不参与核心评分与榜单
        self.assertNotIn("588000", [x["symbol"] for x in ov["rank_flow"]])
        self.assertNotIn("588000", [x["symbol"] for x in ov["rank_market"]])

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
        self.assertEqual(sig["rule_version"], "signal_v4")
        self.assertEqual(sig["state"], "entry_strong")
        self.assertIn("明确进场", sig["verdict"])
        self.assertGreaterEqual(sig["score"], 70.0)
        self.assertIsNotNone(ov["summary"]["avg_amplitude_pct"])
        self.assertGreater(ov["summary"]["avg_amplitude_pct"], 0)
        self.assertIn("outflow_persistence", ov["summary"])
        self.assertIn("breadth_outflow", ov["summary"])

    def test_available_view_dates_includes_quote_day(self):
        pool, daily, shares, _ = self._build()
        q = {
            "510300": {"trade_date": "2026-11-24", "price": 4.1,
                       "active_net_buy_yi": 1.0},
            "159915": {"trade_date": "2026-11-24", "price": 2.0,
                       "active_net_buy_yi": -1.0},
        }
        vd = available_view_dates(pool, daily, shares, q)
        self.assertEqual(vd[-1], "2026-11-24")
        self.assertIn("2026-11-23", vd)
        # 份额确认日仍止于 11-23（available_overview_dates 只看份额覆盖）
        self.assertEqual(available_overview_dates(pool, daily, shares)[-1], "2026-11-23")

    def test_partial_share_on_latest_date_visible(self):
        pool, daily, shares, quotes = self._build(lag_szse=True)
        # 最新可查看日 = 2026-11-23（日线+行情）；B 份额未更新 → 页面仍按 11-23 对齐，份额未齐暂不评分
        ov = compute_overview(pool, daily, shares, quotes)
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["target_date"], "2026-11-23")
        self.assertEqual(ov["latest_view_date"], "2026-11-23")
        self.assertEqual(ov["latest_share_date"], "2026-11-22")
        self.assertFalse(ov["share_complete"])
        self.assertTrue(ov["share_partial"])
        self.assertFalse(ov["share_pending"])
        self.assertAlmostEqual(ov["summary"]["active_net_buy_yi"], 6.41)
        self.assertEqual(ov["signal"]["state"], "partial")
        self.assertIn("份额未齐", ov["signal"]["verdict"])
        self.assertIn("share_partial", ov["signal"]["flags"])
        self.assertIn("份额部分披露", ov["cross"]["title"])
        self.assertIn("暂不评分", ov["cross"]["title"])
        self.assertTrue(any("份额仅覆盖" in n for n in ov["notes"]))
        a = [x for x in ov["items"] if x["symbol"] == "510300"][0]
        b = [x for x in ov["items"] if x["symbol"] == "159915"][0]
        self.assertEqual(a["share_date"], "2026-11-23")
        self.assertIsNotNone(a["net_subscription_yi"])
        self.assertEqual(b["share_date"], "")
        self.assertTrue(b["share_pending"])
        self.assertIsNone(b["net_subscription_yi"])
        # 份额未齐：资金申购榜不排名；明线资金榜仍独立按主动净买入展示
        self.assertEqual(ov["rank_flow_kind"], "share_partial")
        self.assertEqual(ov["rank_flow"], [])
        self.assertEqual(ov["rank_market_kind"], "active")
        self.assertEqual(len(ov["rank_market"]), 2)

    def test_unified_quote_day_with_pending_shares(self):
        pool, daily, shares, _quotes = self._build()
        q_date = "2026-11-24"
        quotes = {
            "510300": {"trade_date": q_date, "price": 4.12, "pct": -1.5,
                       "amount_yi": 300.0, "active_net_buy_yi": 12.5},
            "159915": {"trade_date": q_date, "price": 1.95, "pct": -2.0,
                       "amount_yi": 120.0, "active_net_buy_yi": -4.5},
        }
        ov = compute_overview(pool, daily, shares, quotes)
        # 所有面板统一按 11-24：行情日即最新数据日，份额待披露（不借用 11-23 份额/评分）
        self.assertEqual(ov["target_date"], q_date)
        self.assertEqual(ov["view_date"], q_date)
        self.assertEqual(ov["latest_share_date"], "2026-11-23")
        self.assertFalse(ov["is_history"])
        self.assertTrue(ov["share_pending"])
        self.assertFalse(ov["share_complete"])
        self.assertEqual(ov["signal"]["state"], "pending")
        self.assertIn("份额待披露", ov["signal"]["verdict"])
        self.assertIsNone(ov["summary"]["net_subscription_yi"])
        sm = ov["summary"]
        self.assertAlmostEqual(sm["active_net_buy_yi"], 8.0)
        self.assertAlmostEqual(sm["total_amount_yi"], 420.0)
        exp_avg20 = (19 * 100 + 200) / 20 + (19 * 50 + 100) / 20
        self.assertAlmostEqual(sm["avg20_amount_yi"], exp_avg20, places=3)
        self.assertAlmostEqual(sm["volume_ratio"], 420.0 / exp_avg20, places=3)
        wa, wb = 300e8 * 4.12, 150e8 * 1.95  # 权重用最近披露份额(11-23)
        exp_w = (-1.5 * wa + -2.0 * wb) / (wa + wb)
        self.assertAlmostEqual(sm["weighted_pct"], exp_w, places=4)
        mk = ov["market"]
        self.assertTrue(mk["available"])
        self.assertEqual(mk["date"], q_date)
        self.assertEqual(mk["flow_kind"], "active")
        self.assertAlmostEqual(mk["flow_value_yi"], 8.0)
        self.assertEqual(mk["rank_flow"][0]["symbol"], "510300")
        # 资金申购榜保持份额口径（待披露为空），明线资金榜独立显示主动净买入
        self.assertEqual(ov["rank_flow_kind"], "share_pending")
        self.assertEqual(ov["rank_flow"], [])
        self.assertEqual(ov["rank_market_kind"], "active")
        self.assertEqual(ov["rank_market"][0]["symbol"], "510300")
        self.assertAlmostEqual(ov["rank_market"][0]["value"], 12.5)
        cross = ov["cross"]
        self.assertIn("份额待披露", cross["title"])
        self.assertIn("不借用前一交易日", cross["desc"])
        self.assertTrue(any("份额尚未披露" in n for n in ov["notes"]))
        it = [x for x in ov["items"] if x["symbol"] == "510300"][0]
        self.assertEqual(it["data_date"], q_date)
        self.assertEqual(it["share_date"], "")
        self.assertTrue(it["share_pending"])
        self.assertIsNone(it["net_subscription_yi"])
        self.assertAlmostEqual(it["active_net_buy_yi"], 12.5)
        self.assertEqual(it["active_net_buy_date"], q_date)
        self.assertAlmostEqual(it["quote_amount_yi"], 300.0)

    def _share_only_fixture(self):
        dates = [f"2026-11-{d:02d}" for d in range(3, 24)]
        pool = [
            {"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "159915", "name": "创业板ETF", "index": "创业板指",
             "group": "core", "enabled": True},
        ]
        daily = {
            "510300": _daily_frame(dates, [100e8] * 21, [4.0] * 20 + [4.02],
                                   [0.0] * 20 + [0.5]),
            "159915": _daily_frame(dates, [50e8] * 21, [2.0] * 21, [0.0] * 21),
        }
        sh_a = [100e8] * 20 + [160e8]  # 单日 +60 亿份 × 4 ≈ +240 亿
        sh_b = [50e8] * 20 + [70e8]    # 单日 +20 亿份 × 2 = +40 亿
        shares = {
            "510300": _share_frame(dates, sh_a, [4.0] * 20 + [4.02]),
            "159915": _share_frame(dates, sh_b, [2.0] * 21),
        }
        return pool, dates, daily, shares

    def test_share_only_cross_view_exact_proxy_and_pending(self):
        pool, dates, daily, shares = self._share_only_fixture()
        d = dates[-1]
        # 1) 同日：份额异动（未放量）+ 主动净买入为负 → 盘面无主动买入确认
        quotes_neg = {
            "510300": {"trade_date": d, "price": 4.02, "active_net_buy_yi": -10.0},
            "159915": {"trade_date": d, "price": 2.0, "active_net_buy_yi": -5.0},
        }
        ov = compute_overview(pool, daily, shares, quotes_neg)
        self.assertIn("share_only", ov["signal"]["flags"])
        self.assertIn("份额异动", ov["signal"]["verdict"])
        cross = ov["cross"]
        self.assertIn("盘面无主动买入确认", cross["title"])
        self.assertIn("一级市场申购/套利", cross["desc"])
        self.assertIn("不应直接视作二级市场扫货", cross["desc"])
        self.assertEqual(cross["tone"], "warning")
        # 2) 同日：份额异动 + 主动净买入为正 → 盘面有买盘配合但未放量确认
        quotes_pos = {
            "510300": {"trade_date": d, "price": 4.02, "active_net_buy_yi": 8.0},
            "159915": {"trade_date": d, "price": 2.0, "active_net_buy_yi": 2.0},
        }
        ov_pos = compute_overview(pool, daily, shares, quotes_pos)
        self.assertIn("share_only", ov_pos["signal"]["flags"])
        self.assertIn("盘面主动净买入为正", ov_pos["cross"]["title"])
        self.assertIn("仍待放量确认", ov_pos["cross"]["title"])
        # 3) 历史日（as_of=11-23）无外盘内盘快照：用东财主力资金代理，明确标注非外盘−内盘
        mf = {
            "510300": {d: {"main_net_yi": -10.0, "super_large_net_yi": -4.0,
                           "large_net_yi": -6.0, "medium_net_yi": 6.0,
                           "small_net_yi": 4.0, "main_ratio": -5.0}},
            "159915": {d: {"main_net_yi": -5.0, "super_large_net_yi": -2.0,
                           "large_net_yi": -3.0, "medium_net_yi": 3.0,
                           "small_net_yi": 2.0, "main_ratio": -4.0}},
        }
        ov_proxy = compute_overview(pool, daily, shares, {}, as_of_date=d, moneyflow=mf)
        self.assertEqual(ov_proxy["target_date"], d)
        self.assertEqual(ov_proxy["market"]["flow_kind"], "em_main_proxy")
        self.assertAlmostEqual(ov_proxy["market"]["em_main_net_yi"], -15.0)
        self.assertAlmostEqual(ov_proxy["summary"]["em_main_net_yi"], -15.0)
        self.assertIsNone(ov_proxy["summary"]["active_net_buy_yi"])
        self.assertIn("share_only", ov_proxy["signal"]["flags"])
        self.assertIn("主力资金净流入（代理）为负/零", ov_proxy["cross"]["title"])
        self.assertIn("非外盘−内盘", ov_proxy["cross"]["desc"])
        self.assertIn("一级市场申购/套利", ov_proxy["cross"]["desc"])
        self.assertTrue(any("东财主力净流入" in n and "代理" in n for n in ov_proxy["notes"]))
        # 两榜独立：资金申购榜始终份额口径；明线资金榜才是东财代理（非外盘−内盘）
        self.assertEqual(ov_proxy["rank_flow_kind"], "share")
        self.assertEqual(ov_proxy["rank_flow"][0]["symbol"], "510300")
        self.assertAlmostEqual(ov_proxy["rank_flow"][0]["value"], 241.2, places=1)
        self.assertEqual(ov_proxy["rank_market_kind"], "em_main_proxy")
        self.assertEqual(ov_proxy["rank_market"][0]["symbol"], "510300")
        self.assertAlmostEqual(ov_proxy["rank_market"][0]["value"], -10.0)
        # 4) 行情快照 11-24 领先时：最新页统一显示 11-24（份额待披露），不混入 11-23 的份额异动
        quotes_lead = {
            "510300": {"trade_date": "2026-11-24", "price": 4.02,
                       "active_net_buy_yi": -12.0},
            "159915": {"trade_date": "2026-11-24", "price": 2.0,
                       "active_net_buy_yi": -3.0},
        }
        ov_lead = compute_overview(pool, daily, shares, quotes_lead)
        self.assertEqual(ov_lead["target_date"], "2026-11-24")
        self.assertTrue(ov_lead["share_pending"])
        self.assertEqual(ov_lead["signal"]["verdict"], "份额待披露")
        self.assertIn("份额待披露", ov_lead["cross"]["title"])
        self.assertAlmostEqual(ov_lead["summary"]["active_net_buy_yi"], -15.0)
        self.assertEqual(ov_lead["rank_flow_kind"], "share_pending")
        self.assertEqual(ov_lead["rank_flow"], [])
        self.assertEqual(ov_lead["rank_market_kind"], "active")
        self.assertEqual(ov_lead["rank_market"][0]["symbol"], "510300")

    def test_quote_history_enables_exact_active_on_history_date(self):
        pool, dates, daily, shares = self._share_only_fixture()
        d = dates[-2]  # 早于最新可查看日(dates[-1]) → 历史回看
        qh = {d: {
            "510300": {"trade_date": d, "price": 4.0, "active_net_buy_yi": 8.0},
            "159915": {"trade_date": d, "price": 2.0, "active_net_buy_yi": 2.0},
        }}
        ov = compute_overview(pool, daily, shares, {}, as_of_date=d, quote_history=qh)
        self.assertTrue(ov["is_history"])
        self.assertEqual(ov["target_date"], d)
        self.assertEqual(ov["market"]["flow_kind"], "active")
        self.assertAlmostEqual(ov["summary"]["active_net_buy_yi"], 10.0)
        self.assertTrue(any("历史回看" in n and "不使用未来数据" in n for n in ov["notes"]))
        it = [x for x in ov["items"] if x["symbol"] == "510300"][0]
        self.assertAlmostEqual(it["active_net_buy_yi"], 8.0)
        self.assertEqual(it["active_net_buy_date"], d)

    def test_stale_quote_from_other_date_not_mixed(self):
        pool, daily, shares, _ = self._build()
        # 行情快照是 11-20，而最新可查看日是 11-23：11-23 不得借用 11-20 的快照
        quotes = {
            "510300": {"trade_date": "2026-11-20", "price": 4.0,
                       "active_net_buy_yi": 9.8},
            "159915": {"trade_date": "2026-11-20", "price": 2.0,
                       "active_net_buy_yi": -3.0},
        }
        ov = compute_overview(pool, daily, shares, quotes)
        self.assertEqual(ov["target_date"], "2026-11-23")
        mk = ov["market"]
        self.assertTrue(mk["available"])  # 日线 D 有量价
        self.assertEqual(mk["flow_kind"], "none")
        self.assertIsNone(mk["active_net_buy_yi"])
        self.assertIsNone(ov["summary"]["active_net_buy_yi"])
        it = [x for x in ov["items"] if x["symbol"] == "510300"][0]
        self.assertIsNone(it["active_net_buy_yi"])
        self.assertIn("无主动净买入/主力资金历史源", " ".join(ov["notes"]))
        self.assertIn("仅暗线评分", ov["cross"]["title"])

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

    def test_structure_20d_and_trend_groups(self):
        pool, daily, shares, _quotes = self._build()
        # ③ 20 日全景：截至最新可用日，数值与概览口径一致
        st = compute_structure_series(pool, daily, shares, days=20)
        self.assertTrue(st["ok"])
        self.assertEqual(st["target_date"], "2026-11-23")
        self.assertTrue(st["daily"])
        last = st["daily"][-1]
        self.assertEqual(last["date"], "2026-11-23")
        self.assertAlmostEqual(last["amount_yi"], 300.0)
        self.assertAlmostEqual(last["net_yi"], 50.8, places=1)
        self.assertAlmostEqual(last["ratio"], 50.8 / 300.0, places=3)
        sm = st["summary"]
        self.assertEqual(sm["attitude"], "持续净申购")
        self.assertEqual(sm["attitude_tone"], "positive")
        self.assertGreater(sm["net_yi"], 0)
        self.assertAlmostEqual(sm["avg_daily_yi"], sm["amount_yi"] / sm["days"])
        # 历史截止日：不得出现未来行
        st_hist = compute_structure_series(pool, daily, shares, end_date="2026-11-20", days=20)
        self.assertTrue(st_hist["ok"])
        self.assertEqual(st_hist["target_date"], "2026-11-20")
        self.assertTrue(all(r["date"] <= "2026-11-20" for r in st_hist["daily"]))

        # ② 资金走势：逐只序列 + 核心聚合
        tr = compute_trend_series(pool, daily, shares, days=260)
        self.assertTrue(tr["ok"])
        self.assertEqual(tr["target_date"], "2026-11-23")
        self.assertEqual(len(tr["pool"]), 3)
        by_code = {p["code"]: p for p in tr["pool"]}
        self.assertAlmostEqual(by_code["510300"]["shares"][-1], 300.0)
        self.assertEqual(len(by_code["510300"]["shares"]), len(tr["dates"]))
        self.assertEqual(len(tr["core"]["shares"]), len(tr["dates"]))
        # 用户可编辑分组：分组构成改变 → 归一化曲线按新成分重算
        g1 = [{"key": "a", "name": "A组", "codes": ["510300"],
               "color_token": "chart_1", "dash": "solid"}]
        g2 = [{"key": "a", "name": "AC组", "codes": ["510300", "588000"],
               "color_token": "chart_1", "dash": "solid"}]
        v1 = build_trend_groups(tr, g1, range_days=5)
        v2 = build_trend_groups(tr, g2, range_days=5)
        self.assertEqual(len(v1["dates"]), 5)
        self.assertAlmostEqual(v1["series"][0]["values"][0], 100.0)
        self.assertNotAlmostEqual(v1["series"][0]["values"][-1],
                                   v2["series"][0]["values"][-1])
        self.assertAlmostEqual(v2["series"][0]["values"][0], 100.0)
        # 空成分分组 / 不在池内的代码不报错
        v3 = build_trend_groups(tr, [{"key": "e", "name": "空", "codes": ["999999"]}],
                                range_days=5)
        self.assertTrue(all(v is None for v in v3["series"][0]["values"]))
        # 全部区间 + 核心摘要
        v_all = build_trend_groups(tr, g1, range_days=0)
        self.assertEqual(len(v_all["dates"]), len(tr["dates"]))
        self.assertIsNotNone(v_all["core"]["net_yi"])
        self.assertIsNotNone(v_all["core"]["share_change_pct"])
        # 无数据/空趋势
        self.assertFalse(compute_structure_series(pool, {}, {})["ok"])
        self.assertFalse(compute_trend_series(pool, {}, {})["ok"])

    def test_history_as_of_no_future_leak_and_backward_snap(self):
        pool, daily, shares, quotes = self._build()
        ov = compute_overview(pool, daily, shares, quotes, as_of_date="2026-11-20")
        self.assertTrue(ov["ok"])
        self.assertTrue(ov["is_history"])
        self.assertEqual(ov["requested_date"], "2026-11-20")
        self.assertEqual(ov["target_date"], "2026-11-20")
        # 未来行情（quotes 日期 11-23）不得用于历史日
        self.assertIsNone(ov["summary"]["active_net_buy_yi"])
        # 历史日只按 11-20 当日数据：明线量价可用，但 11-23 快照不得混入
        self.assertTrue(ov["market"]["available"])
        self.assertEqual(ov["market"]["flow_kind"], "none")
        self.assertIn("仅暗线评分", ov["cross"]["title"])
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
        # 所选日 11-23 是交易日：即使深交所份额滞后也不跳回 11-22，而是按 11-23 显示（份额未齐）
        pool_lag, daily_lag, shares_lag, quotes_lag = self._build(lag_szse=True)
        ov3 = compute_overview(pool_lag, daily_lag, shares_lag, quotes_lag,
                               as_of_date="2026-11-23")
        self.assertTrue(ov3["ok"])
        self.assertEqual(ov3["requested_date"], "2026-11-23")
        self.assertEqual(ov3["target_date"], "2026-11-23")
        self.assertTrue(ov3["share_partial"])
        self.assertFalse(ov3["is_history"])  # 11-23 即最新可查看日
        self.assertFalse(any("向前回退" in n for n in ov3["notes"]))
        # 所选日超出本地最新可查看日：只向前回退到最近有数据日并标注
        ov_back = compute_overview(pool, daily, shares, quotes, as_of_date="2026-11-25")
        self.assertTrue(ov_back["ok"])
        self.assertEqual(ov_back["target_date"], "2026-11-23")
        self.assertTrue(any("向前回退" in n and "2026-11-25" in n for n in ov_back["notes"]))
        # 早于所有可用日：明确无数据，不往后借数据
        ov4 = compute_overview(pool, daily, shares, quotes, as_of_date="2026-11-01")
        self.assertFalse(ov4["ok"])
        self.assertTrue(ov4["is_history"])
        self.assertEqual(ov4["target_date"], "")
        self.assertTrue(any("暂无足够历史数据" in n for n in ov4["notes"]))


    def test_history_coverage_dynamic_listed_universe(self):
        # 方案 B：4 只核心；C/D 晚于 A/B 上市（首次有日线=日期 dates[15]）
        dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2021-03-01", periods=30)]
        pool = [
            {"symbol": "510300", "name": "A", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "510310", "name": "B", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "159915", "name": "C", "index": "创业板指",
             "group": "core", "enabled": True},
            {"symbol": "159919", "name": "D", "index": "沪深300",
             "group": "core", "enabled": True},
        ]
        daily, shares = {}, {}
        amounts = [100e8] * len(dates)
        closes = [4.0] * len(dates)
        pcts = [0.0] * len(dates)
        for code in ("510300", "510310"):
            daily[code] = _daily_frame(dates, amounts, closes, pcts)
            shares[code] = _share_frame(
                dates, [100e8 + i * 1e8 for i in range(len(dates))], closes)
        later = dates[15:]
        for code in ("159915", "159919"):
            daily[code] = _daily_frame(later, amounts[len(dates) - len(later):],
                                       closes[len(dates) - len(later):],
                                       pcts[len(dates) - len(later):])
            shares[code] = _share_frame(
                later, [50e8 + i * 1e8 for i in range(len(later))],
                [2.0] * len(later))
        avail = available_overview_dates(pool, daily, shares)
        self.assertIn(dates[5], avail)       # 当时上市 2/2，按 2 只计算覆盖率 100%
        self.assertNotIn(dates[15], avail)   # 新上市首日无前一份额（4 只中 2 只有效）
        self.assertIn(dates[16], avail)

        ov = compute_overview(pool, daily, shares, None, as_of_date=dates[5])
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["target_date"], dates[5])
        self.assertEqual(ov["summary"]["core_total"], 2)
        self.assertEqual(ov["summary"]["core_listed"], 2)
        self.assertEqual(ov["summary"]["core_pool_total"], 4)
        self.assertEqual(sorted(it["symbol"] for it in ov["items"]),
                         ["510300", "510310"])
        self.assertTrue(any("当时已上市" in n or "当日核心池已上市 2/4" in n
                            for n in ov["notes"]))
        self.assertEqual(ov["missing"], [])
        # 晚些日子：4 只都已上市，按 4 只覆盖/评分
        ov2 = compute_overview(pool, daily, shares, None, as_of_date=dates[20])
        self.assertTrue(ov2["ok"])
        self.assertEqual(ov2["summary"]["core_total"], 4)
        self.assertEqual(len(ov2["items"]), 4)
        # 上市不足 50% 门槛：6 只核心仅 2 只上市 → 早期日不可用
        six = list(pool) + [
            {"symbol": "588080", "name": "E", "index": "科创50",
             "group": "core", "enabled": True},
            {"symbol": "588050", "name": "F", "index": "科创50",
             "group": "core", "enabled": True},
        ]
        self.assertNotIn(dates[5], available_overview_dates(six, daily, shares))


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

    def test_parse_tencent_quotes_extended_fields(self):
        f = [""] * 88
        f[0], f[1], f[2] = "1", "沪深300ETF", "510300"
        f[3], f[4], f[5] = "4.032", "4.065", "4.060"
        f[6], f[7], f[8] = "48409245", "35446866", "12962378"
        f[30] = "20261222161449"
        f[33], f[34] = "4.072", "4.027"
        f[35] = "4.032/48409245/19559191869"
        f[37] = "1955919"
        f[43] = "1.11"
        out = parse_tencent_quotes('v_sh510300="' + "~".join(f) + '";')
        q = out["510300"]
        self.assertEqual(q["trade_date"], "2026-12-22")
        self.assertAlmostEqual(q["prev_close"], 4.065)
        self.assertAlmostEqual(q["pct"], -0.8118, places=3)
        self.assertAlmostEqual(q["high"], 4.072)
        self.assertAlmostEqual(q["low"], 4.027)
        self.assertAlmostEqual(q["amplitude_pct"], 1.107, places=2)
        self.assertAlmostEqual(q["amount_yi"], 195.5919, places=3)
        self.assertAlmostEqual(q["active_net_buy_yi"], 90.66, places=1)
        # 缺字段样本仍可解析：新增字段为 None，不造数
        minimal = parse_tencent_quotes(
            'v_sh510300="1~沪深300ETF~510300~4.065~4.070~4.050~8967281~5688577~3278704~'
            '4.064~15748~~20261215161435~-0.005~-0.12";')["510300"]
        self.assertIsNone(minimal["amount_yi"])
        self.assertAlmostEqual(minimal["pct"], -0.1229, places=3)
        self.assertIsNone(minimal["high"])

    def test_parse_eastmoney_fflow(self):
        payload = {"data": {"code": "510300", "klines": [
            "2026-12-22,-376181568.0,290734974.0,85446576.0,-782820416.0,"
            "406638848.0,-1.92,1.49,0.44,-4.00,2.08,4.032,-0.81,0.00,0.00",
            "bad,1,2",
        ]}}
        out = parse_eastmoney_fflow(payload)
        self.assertEqual(list(out), ["2026-12-22"])
        rec = out["2026-12-22"]
        self.assertAlmostEqual(rec["main_net_yi"], -3.7618, places=4)
        self.assertAlmostEqual(rec["super_large_net_yi"], 4.0664, places=4)
        self.assertAlmostEqual(rec["large_net_yi"], -7.8282, places=4)
        self.assertAlmostEqual(rec["small_net_yi"], 2.9073, places=3)
        self.assertAlmostEqual(rec["medium_net_yi"], 0.8545, places=4)
        self.assertAlmostEqual(rec["main_ratio"], -1.92)
        self.assertAlmostEqual(rec["close"], 4.032)
        self.assertAlmostEqual(rec["pct"], -0.81)
        self.assertEqual(parse_eastmoney_fflow({}), {})
        self.assertEqual(parse_eastmoney_fflow({"data": {"klines": None}}), {})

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
        flow = {"510300": {
            dates[-1]: {"main_net_yi": 0.5, "super_large_net_yi": 0.3,
                        "large_net_yi": 0.2, "medium_net_yi": -0.2,
                        "small_net_yi": -0.3, "main_ratio": 0.5},
            dates[-2]: {"main_net_yi": -0.2, "super_large_net_yi": -0.1,
                        "large_net_yi": -0.1, "medium_net_yi": 0.1,
                        "small_net_yi": 0.1, "main_ratio": -0.2},
        }}
        with mock.patch("data.etf_flow_service.fetch_etf_daily_adjusted",
                        return_value=daily), \
                mock.patch("data.etf_flow_service.fetch_sse_shares",
                           return_value=(sse, [])), \
                mock.patch("data.etf_flow_service.fetch_szse_shares",
                           return_value=({}, [])), \
                mock.patch("data.etf_flow_service.fetch_etf_nav",
                           return_value=(nav, [])), \
                mock.patch("data.etf_flow_service.fetch_tencent_quotes",
                           return_value=quotes), \
                mock.patch("data.etf_flow_service.fetch_eastmoney_fflow",
                           return_value=(flow, [])):
            res = refresh_pool(pool=pool, lookback=15)
            self.assertEqual(res["share_ok"], 1)
            self.assertEqual(res["daily_ok"], 1)
            self.assertEqual(res["moneyflow_ok"], 1)
            ov = load_cached_overview(pool=pool)
            self.assertTrue(ov["ok"])
            self.assertEqual(ov["target_date"], dates[-1])
            self.assertEqual(ov["summary"]["net_subscription_yi"], 4.0)
            self.assertEqual(ov["summary"]["active_net_buy_yi"], 1.23)
            self.assertEqual(ov["market"]["flow_kind"], "active")
            self.assertEqual(ov["signal"]["state"], "normal")
            receipts = load_source_receipts()
            self.assertEqual(receipts["sse_share"]["status"], "ok")
            self.assertEqual(receipts["tencent_quote"]["rows"], 1)
            self.assertEqual(receipts["eastmoney_fflow"]["rows"], 2)
            # 刷新同时写入本地明线历史：行情快照归档 + 东财资金流代理
            from data.etf_flow_store import (load_moneyflow_history,
                                             load_quote_history)
            qh = load_quote_history()
            self.assertIn(dates[-1], qh)
            self.assertAlmostEqual(qh[dates[-1]]["510300"]["active_net_buy_yi"], 1.23)
            mf = load_moneyflow_history()
            self.assertIn(dates[-1], mf["510300"])
            self.assertIn(dates[-2], mf["510300"])
            # 历史回看：服务层返回可回看日 + 按所选日计算（该日无外盘内盘→东财代理）
            meta = load_pool_overview_and_meta(pool=pool, as_of_date=dates[-2])
            # ★性能护栏：同一批 df 传同一个 cache 时行字典按对象身份复用（不再每个计算函数重转）
            _cache = {}
            self.assertIs(_frame_rows(daily, _cache), _frame_rows(daily, _cache))
            self.assertIsNot(_frame_rows(daily), _frame_rows(daily))
            self.assertEqual(meta["history_dates"][-1], dates[-1])
            self.assertIn(dates[-1], meta["trading_dates"])
            self.assertIn(dates[-1], meta["view_dates"])
            self.assertEqual(meta["latest_view_date"], dates[-1])
            self.assertNotIn(dates[0], meta["history_dates"])
            hist = meta["overview"]
            self.assertTrue(hist["ok"])
            self.assertTrue(hist["is_history"])
            self.assertEqual(hist["target_date"], dates[-2])
            self.assertIsNone(hist["summary"]["active_net_buy_yi"])
            self.assertEqual(hist["market"]["flow_kind"], "em_main_proxy")
            self.assertAlmostEqual(hist["summary"]["em_main_net_yi"], -0.2)
            self.assertTrue(any("历史回看" in n for n in hist["notes"]))
            self.assertTrue(any("代理" in n for n in hist["notes"]))
            # M2 元数据随页面刷新返回，且历史截止日不泄漏未来
            self.assertTrue(meta["structure"]["ok"])
            self.assertTrue(meta["trend"]["ok"])
            self.assertTrue(all(r["date"] <= dates[-2]
                                for r in meta["structure"]["daily"]))
            self.assertEqual(meta["trend"]["dates"][-1], dates[-2])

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
                mock.patch("data.etf_flow_service.fetch_eastmoney_fflow",
                           return_value=({}, [])), \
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
                            return_value={}), \
                    mock.patch("data.etf_flow_service.fetch_eastmoney_fflow",
                               return_value=({}, [])):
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

    def test_history_coverage_and_range_backfill_resume(self):
        from data.etf_flow_service import (available_history_dates,
                                           backfill_range, history_coverage,
                                           load_cached_overview)
        from data.market_db import get_lake
        ds = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2021-01-04", periods=80)]
        lake = get_lake()
        pool = [
            {"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
             "group": "core", "enabled": True},
            {"symbol": "159915", "name": "创业板ETF", "index": "创业板指",
             "group": "core", "enabled": True},
        ]
        for code, base, amt in (("510300", 4.0, 100e8), ("159915", 2.0, 50e8)):
            daily = pd.DataFrame({
                "date": ds, "open": [base] * len(ds), "high": [base] * len(ds),
                "low": [base] * len(ds), "close": [base] * len(ds),
                "volume": [1e8] * len(ds), "symbol": [code] * len(ds),
                "amount": [amt] * len(ds), "pct": [0.0] * len(ds),
            })
            self.assertTrue(lake.save_data("etf_daily", code, daily))
        recent = ds[-20:]
        for code, base in (("510300", 4.0), ("159915", 2.0)):
            start_idx = len(ds) - len(recent)
            step = 1e8 if code == "510300" else 0.5e8
            base_sh = 100e8 if code == "510300" else 50e8
            share_df = pd.DataFrame({
                "date": recent,
                "shares": [base_sh + (start_idx + i) * step for i in range(len(recent))],
                "nav": [base] * len(recent), "nav_source": ["eastmoney"] * len(recent),
                "shares_source": ["sse" if code == "510300" else "szse"] * len(recent),
                "fetched_at": ["2026-12-15 20:00:00"] * len(recent),
            })
            self.assertTrue(lake.save_data("etf_share_daily", code, share_df))

        cov0 = history_coverage(pool=pool)
        self.assertEqual(cov0["daily_start"], ds[0])
        self.assertEqual(cov0["share_start"], ds[-20])
        self.assertEqual(cov0["missing_days"], 61)  # ds[0..60] 覆盖不足（含首日无前一份额）
        self.assertEqual(cov0["missing_first"], ds[0])
        self.assertEqual(cov0["available_count"], 19)
        req = history_coverage(pool=pool, start_date=ds[0], end_date=ds[19])
        self.assertEqual(req["requested_missing_days"], 20)
        self.assertEqual(req["requested_available"], 0)

        seen = {"sse": [], "szse": [], "nav": []}

        def fake_sse(dates, codes, progress_cb=None, cancel_cb=None):
            seen["sse"].append(list(dates))
            idx = {d: i for i, d in enumerate(ds)}
            data = {}
            for d in dates:
                if progress_cb:
                    progress_cb(dates.index(d) + 1, len(dates), f"SSE {d}")
                data[d] = {"510300": float(100e8 + idx[d] * 1e8)}
            return data, []

        def fake_szse(a, b, codes, progress_cb=None, cancel_cb=None):
            seen["szse"].append((a, b))
            idx = {d: i for i, d in enumerate(ds)}
            data = {}
            for d in ds:
                if a <= d <= b:
                    data[d] = {"159915": float(50e8 + idx[d] * 0.5e8)}
            if progress_cb:
                progress_cb(1, 1, f"SZSE {a}~{b}")
            return data, []

        def fake_nav(codes, start, end, progress_cb=None, cancel_cb=None):
            seen["nav"].append((list(codes), start, end))
            data = {}
            for code in codes:
                base = 4.0 if code == "510300" else 2.0
                data[code] = {d: base for d in ds if start <= d <= end}
            if progress_cb:
                progress_cb(len(codes), len(codes), "NAV")
            return data, []

        def fake_daily(_code):
            raise AssertionError("本地日线已覆盖，不应再抓日线")

        progresses = []
        with mock.patch("data.etf_flow_service.fetch_sse_shares", side_effect=fake_sse), \
                mock.patch("data.etf_flow_service.fetch_szse_shares", side_effect=fake_szse), \
                mock.patch("data.etf_flow_service.fetch_etf_nav", side_effect=fake_nav), \
                mock.patch("data.etf_flow_service.fetch_etf_daily_adjusted",
                           side_effect=fake_daily):
            res = backfill_range(
                pool=pool, start_date=ds[0], end_date=ds[-1], include_nav=True,
                progress_cb=lambda d, t, m: progresses.append((d, t, m)))
            self.assertTrue(res["ok"])
            self.assertFalse(res["nothing_to_do"])
            self.assertEqual(res["sse_dates"], len(ds) - 20)
            self.assertEqual(res["sse_ok"], len(ds) - 20)
            self.assertGreaterEqual(res["szse_ok"], 1)
            self.assertEqual(res["nav_codes_ok"], 2)
            self.assertGreater(res["coverage_after"]["available_count"],
                               cov0["available_count"])
            self.assertGreater(len(progresses), 0)
            for code in ("510300", "159915"):
                merged = lake.load_data("etf_share_daily", code)
                got = sorted(str(x)[:10] for x in merged["date"].tolist())
                self.assertEqual(got, ds)
            avail = available_history_dates(pool)
            self.assertIn(ds[1], avail)
            self.assertEqual(avail[-1], ds[-1])
            hist = load_cached_overview(pool=pool, as_of_date=ds[5])
            self.assertTrue(hist["ok"])
            self.assertEqual(hist["target_date"], ds[5])
            self.assertEqual(hist["summary"]["core_total"], 2)
            self.assertEqual(len(hist["items"]), 2)
            receipts = load_source_receipts()
            self.assertEqual(receipts["backfill"]["status"], "ok")
            self.assertEqual(receipts["backfill"]["range"], [ds[0], ds[-1]])
            self.assertIn("批量历史回补", receipts["backfill"]["name"])

            # 二次调用：全部覆盖 → 跳过所有请求、无事可做
            seen2 = {"sse": [], "szse": [], "nav": []}
            with mock.patch("data.etf_flow_service.fetch_sse_shares",
                            side_effect=lambda *a, **k: (seen2["sse"].append(a), ({}, []))[1]), \
                    mock.patch("data.etf_flow_service.fetch_szse_shares",
                               side_effect=lambda *a, **k: (seen2["szse"].append(a), ({}, []))[1]), \
                    mock.patch("data.etf_flow_service.fetch_etf_nav",
                               side_effect=lambda *a, **k: (seen2["nav"].append(a), ({}, []))[1]):
                res2 = backfill_range(pool=pool, start_date=ds[0], end_date=ds[-1],
                                      include_nav=True)
            self.assertTrue(res2["nothing_to_do"])
            self.assertEqual(seen2, {"sse": [], "szse": [], "nav": []})

    def test_backfill_range_cancel_keeps_committed_and_resumes(self):
        from data.etf_flow_feed import EtfFlowCancelled
        from data.etf_flow_service import backfill_range
        from data.market_db import get_lake
        ds = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2021-05-03", periods=50)]
        lake = get_lake()
        pool = [{"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
                 "group": "core", "enabled": True}]
        daily = pd.DataFrame({
            "date": ds, "open": [4.0] * len(ds), "high": [4.0] * len(ds),
            "low": [4.0] * len(ds), "close": [4.0] * len(ds),
            "volume": [1e8] * len(ds), "symbol": ["510300"] * len(ds),
            "amount": [100e8] * len(ds), "pct": [0.0] * len(ds),
        })
        self.assertTrue(lake.save_data("etf_daily", "510300", daily))
        calls = {"n": 0, "seen": []}

        def fake_sse(dates, codes, progress_cb=None, cancel_cb=None):
            calls["n"] += 1
            calls["seen"].append(list(dates))
            if calls["n"] == 2:
                raise EtfFlowCancelled("stop")
            idx = {d: i for i, d in enumerate(ds)}
            return {d: {"510300": float(100e8 + idx[d] * 1e8)} for d in dates}, []

        with mock.patch("data.etf_flow_service.fetch_sse_shares", side_effect=fake_sse), \
                mock.patch("data.etf_flow_service.fetch_etf_daily_adjusted",
                           side_effect=AssertionError("不应抓日线")):
            with self.assertRaises(EtfFlowCancelled):
                backfill_range(pool=pool, start_date=ds[0], end_date=ds[-1],
                               include_nav=False)
            # 第一批 20 日已合并落盘；第二批被取消
            partially = lake.load_data("etf_share_daily", "510300")
            got = sorted(str(x)[:10] for x in partially["date"].tolist())
            self.assertEqual(got, ds[:20])
            self.assertEqual(calls["seen"][0], ds[:20])
            # 再次回补：从缺口续传，不重抓前 20 日
            res = backfill_range(pool=pool, start_date=ds[0], end_date=ds[-1],
                                 include_nav=False)
            self.assertTrue(res["ok"])
            self.assertEqual(calls["seen"][2][0], ds[20])  # 续传从第 21 个交易日开始
            merged = lake.load_data("etf_share_daily", "510300")
            got2 = sorted(str(x)[:10] for x in merged["date"].tolist())
            self.assertEqual(got2, ds)


if __name__ == "__main__":
    unittest.main()
