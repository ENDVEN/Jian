"""ETF-FLOW-TOPIC M1 UI 冒烟：交易系统子分类排序、国家队跟踪页、池编辑。"""
from __future__ import annotations

import copy
import os
import tempfile
import time
import unittest
from unittest import mock

import pandas as pd
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from config import settings
from core.preferences import DEFAULTS, preferences
from data.etf_flow_contracts import default_pool
from data.etf_flow_store import (load_pool, load_trend_groups, save_pool,
                                 save_quotes, save_source_receipts)
from data.index_valuation_history import (HISTORY_COLUMNS,
                                          ZONE_INDEX_VALUATION_HISTORY)
from data.market_db import get_lake
from ui.dialogs.etf_flow_backfill import BackfillDialog
from ui.dialogs.etf_flow_history import HistoryDateDialog
from ui.dialogs.etf_flow_pool import PoolEditDialog
from ui.dialogs.etf_flow_trend_groups import TrendGroupEditDialog
from ui.theme import DARK, set_theme
import ui.views.etf_flow as etf_flow_mod
from ui.widgets.etf_flow_m2 import TrendLegendItem
from ui.views.etf_flow import EtfFlowView
from ui.views.trading_system import PREF_KEY, TradingSystemView

import ui.workers_etf_flow as worker_mod
from ui.workers_etf_flow import CostPageLoadWorker, RescuePageLoadWorker

app = QApplication.instance() or QApplication([])


def _wait_until(pred, timeout: float = 8.0) -> bool:
    """离屏等待后台 Worker 信号回主线程（处理事件循环，带超时）。"""
    end = time.perf_counter() + timeout
    while not pred():
        app.processEvents()
        if time.perf_counter() >= end:
            break
        time.sleep(0.005)
    app.processEvents()
    return bool(pred())


def _seed_flow_data(root: str):
    dates = pd.bdate_range("2026-11-02", periods=21)
    ds = [d.strftime("%Y-%m-%d") for d in dates]
    lake = get_lake()
    pool = [
        {"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
         "group": "core", "enabled": True},
        {"symbol": "159915", "name": "创业板ETF", "index": "创业板指",
         "group": "core", "enabled": True},
        {"symbol": "588000", "name": "科创50ETF", "index": "科创50",
         "group": "extended", "enabled": True},
    ]
    for code, base, amt0, nav in (("510300", 4.0, 100e8, 4.0),
                                  ("159915", 2.0, 50e8, 2.0),
                                  ("588000", 1.0, 10e8, 1.0)):
        closes = [base] * 20 + [base * 0.99]
        daily = pd.DataFrame({
            "date": dates, "open": closes, "high": closes, "low": closes,
            "close": closes, "volume": [1e8] * 21, "symbol": [code] * 21,
            "amount": [amt0] * 20 + [amt0 * 1.5],
            "pct": [0.0] * 20 + [-1.0],
        })
        assert lake.save_data("etf_daily", code, daily)
        shares = [100e8 + i * 1e8 for i in range(21)]
        share_df = pd.DataFrame({
            "date": ds, "shares": shares, "nav": [nav] * 21,
            "nav_source": ["eastmoney"] * 21,
            "shares_source": ["sse" if code == "510300" else "szse"] * 21,
            "fetched_at": ["2026-12-15 20:00:00"] * 21,
        })
        assert lake.save_data("etf_share_daily", code, share_df)
    bench_df = pd.DataFrame({
        "date": ds,
        "pe": [16.0] * len(ds), "pb": [1.5] * len(ds),
        "xilv": [2.0] * len(ds), "roe": [0.09] * len(ds),
        "close": [4800.0 + i * 5.0 for i in range(len(ds))],
        "source": ["test"] * len(ds),
        "fetched_at": ["2026-12-15 20:00:00"] * len(ds),
    })[list(HISTORY_COLUMNS)]
    assert lake.save_data(ZONE_INDEX_VALUATION_HISTORY, "000985.CSI", bench_df)
    save_pool(pool)
    save_quotes({"updated_at": "2026-12-15 20:00:00", "quotes": {
        "510300": {"trade_date": ds[-1], "price": 3.96, "active_net_buy_yi": 9.8},
        "159915": {"trade_date": ds[-1], "price": 1.98, "active_net_buy_yi": -3.39},
    }})
    save_source_receipts({
        "updated_at": "2026-12-15 20:00:00",
        "pool": {"name": "ETF 池", "status": "ok", "rows": 3, "data_date": ds[-1],
                 "updated_at": "2026-12-15 20:00:00", "note": "3/3"},
        "sse_share": {"name": "上交所 ETF 份额", "status": "ok", "rows": 21,
                      "data_date": ds[-1], "updated_at": "2026-12-15 20:00:00"},
        "szse_share": {"name": "深交所 ETF 份额", "status": "ok", "rows": 21,
                       "data_date": ds[-1], "updated_at": "2026-12-15 20:00:00"},
        "eastmoney_nav": {"name": "东财历史净值", "status": "ok", "rows": 63,
                          "data_date": ds[-1], "updated_at": "2026-12-15 20:00:00"},
        "sina_daily": {"name": "新浪 ETF 日线", "status": "ok", "rows": 3,
                       "data_date": ds[-1], "updated_at": "2026-12-15 20:00:00"},
        "tencent_quote": {"name": "腾讯行情快照", "status": "ok", "rows": 2,
                          "data_date": ds[-1], "updated_at": "2026-12-15 20:00:00"},
    })


class TestEtfFlowUI(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_path = preferences.path
        self._old_data = dict(preferences._data)
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_etf_flow_ui_")
        settings.USER_DATA_DIR = self._tmp.name
        preferences.path = os.path.join(self._tmp.name, "preferences.json")
        preferences._data = dict(DEFAULTS)
        _seed_flow_data(self._tmp.name)

    def tearDown(self):
        set_theme("light")
        settings.USER_DATA_DIR = self._old_dir
        preferences.path = self._old_path
        preferences._data = self._old_data
        self._tmp.cleanup()

    def test_trading_system_loads_etf_data_once(self):
        """切到交易系统只准全量算一次：构造期一次，页签首次选中不再重复。"""
        real = etf_flow_mod.load_pool_overview_and_meta
        with mock.patch.object(etf_flow_mod, 'load_pool_overview_and_meta',
                               side_effect=real) as loader:
            view = TradingSystemView(None, subpages=[
                ('etf_flow', '国家队跟踪', lambda: EtfFlowView(None))])
            self.assertEqual(loader.call_count, 1)
            view.deleteLater()

    def test_trading_system_switch_back_skips_heavy_refresh(self):
        """★2026-12-19：指数估值切回国家队跟踪时，数据未变不得重算概览/走势（防卡顿）。"""
        ts = TradingSystemView(None, subpages=[
            ('etf_flow', '国家队跟踪', lambda: EtfFlowView(None)),
            ('index_valuation', '指数估值', lambda: QWidget()),
        ])
        etf = ts.etf_flow_view
        # 先消耗构造期的一次性 _skip_next_tab_refresh
        ts.tabs.setCurrentIndex(1)
        app.processEvents()
        ts.tabs.setCurrentIndex(0)
        app.processEvents()
        with mock.patch.object(etf_flow_mod, 'load_pool_overview_and_meta',
                               side_effect=AssertionError("切回不应重算")) as loader:
            ts.tabs.setCurrentIndex(1)
            app.processEvents()
            t0 = time.perf_counter()
            ts.tabs.setCurrentIndex(0)
            app.processEvents()
            dt = time.perf_counter() - t0
            self.assertEqual(loader.call_count, 0)
            self.assertLess(dt, 0.25)
        # 数据签名变化后会刷新（刷新一次即可）
        real = etf_flow_mod.load_pool_overview_and_meta
        with mock.patch.object(etf_flow_mod, 'load_pool_overview_and_meta',
                               side_effect=real) as loader2:
            etf._last_refresh_sig = ("stale",)
            ts.tabs.setCurrentIndex(1)
            app.processEvents()
            ts.tabs.setCurrentIndex(0)
            app.processEvents()
            self.assertEqual(loader2.call_count, 1)
            self.assertIsNotNone(etf._last_refresh_sig)
            self.assertNotEqual(etf._last_refresh_sig, ("stale",))
        ts.deleteLater()

    def test_data_signature_and_refresh_scope(self):
        """★2.59：签名纳入轮次覆盖/走势分组；刷新只重算当前页签，非当前重页签延迟加载。"""
        view = EtfFlowView(None)
        view._goto_tab("cost")
        app.processEvents()
        self.assertTrue(_wait_until(lambda: view._cost_loaded and not view._cost_loading))
        self.assertTrue(view._cost_loaded)
        view._goto_tab("overview")
        app.processEvents()
        view.refresh_page()
        self.assertFalse(view._cost_loaded)
        self.assertFalse(view._rescue_loaded)
        # 再进成本页：懒加载恢复正常且结果可用
        view._goto_tab("cost")
        app.processEvents()
        self.assertTrue(_wait_until(lambda: view._cost_loaded and not view._cost_loading))
        self.assertTrue(view._cost_loaded)
        self.assertTrue(view._cost_data.get("ok"), view._cost_data.get("reason"))
        # 数据签名纳入轮次覆盖与走势分组文件
        sig_before = view._data_refresh_signature()
        for fn in ("etf_flow_round_overrides.json", "etf_flow_trend_groups.json"):
            p = os.path.join(settings.USER_DATA_DIR, fn)
            old = None
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as fh:
                    old = fh.read()
            time.sleep(0.02)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("{}")
            sig_after = view._data_refresh_signature()
            self.assertNotEqual(sig_after, sig_before, fn)
            if old is None:
                os.remove(p)
            else:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(old)
            sig_before = view._data_refresh_signature()
        view.close()
        view.deleteLater()

    def test_trend_legend_value_is_not_top_level_window(self):
        """★回归：图例值标签必须先入布局再 setVisible，否则会闪成独立小白窗。"""
        for text in ("+1.23%", ""):
            item = TrendLegendItem("g1", "沪深300", "#1976D2", latest_text=text)
            self.assertFalse(item.lbl_value.isWindow(),
                             f"latest_text={text!r} 时 EtfLegendValue 仍是顶层窗口")
            self.assertIs(item.lbl_value.parent(), item)
            self.assertEqual(item.lbl_value.isVisibleTo(item), bool(text))
            # ★2026-12-19：图例不再挂 graphics effect（Qt 6.11.2 绘制原生崩溃风险）
            self.assertIsNone(item.graphicsEffect())
            item.set_hidden_state(True)
            self.assertIsNone(item.graphicsEffect())
            item.deleteLater()

    def test_etf_flow_view_renders_overview_detail_source(self):
        view = EtfFlowView(None)
        self.assertEqual([view.tabs.tabText(i) for i in range(view.tabs.count())],
                         ["概览", "救市监测", "资金走势", "成本跟踪", "资金结构",
                          "成分明细", "数据来源"])
        self.assertTrue(view._overview.get("ok"))
        self.assertEqual(view._overview.get("target_date"), "2026-11-30")
        # 仪表分数在环内，标题外置；不再把标签画进圆环
        self.assertIsNotNone(view.gauge._score)
        self.assertEqual(view.lbl_gauge.text(), "信号强度")
        # 分数与 /100 明确上下排布，不重叠（防回归）
        score_rect, sub_rect = view.gauge._text_rects()
        self.assertFalse(score_rect.intersects(sub_rect))
        self.assertLessEqual(score_rect.bottom(), sub_rect.top())
        self.assertGreater(score_rect.top(), 0)
        self.assertLess(sub_rect.bottom(), view.gauge.height())
        self.assertEqual(view.lbl_verdict.text(), "常规净申购 · 常规")
        sig = view._overview.get("signal") or {}
        self.assertEqual(sig.get("state"), "normal")
        self.assertEqual(sig.get("flow_direction"), "in")
        self.assertEqual(view.lbl_state.text(), "常规申赎")
        self.assertEqual(view.lbl_weight_note.text(),
                         "权重 30 / 40 / 20 / 10 · 分项贡献可解释")
        # 中性 / 腾挪状态的分项标签与权重随状态切换，零值不画误导性微条
        orig_overview = copy.deepcopy(view._overview)
        neutral = copy.deepcopy(orig_overview)
        neutral["signal"] = {
            "score": 6.0, "state": "neutral", "tone": "neutral",
            "verdict": "无动作 · 平静", "desc": "", "caps": [],
            "components": {"V": 20.0, "F": 0.0, "P": 0.0, "C": 0.0},
        }
        view._overview = neutral
        view._render()
        self.assertEqual(view.lbl_state.text(), "中性")
        self.assertEqual(view.comp_cards["F"].lbl_name.text(), "F 当日净申赎")
        self.assertEqual(view.comp_cards["C"].lbl_name.text(), "C 方向确认")
        self.assertEqual(view.comp_cards["F"].lbl_val.text(), "0")
        self.assertEqual(view.comp_cards["F"].bar._ratio, 0.0)
        self.assertEqual(view.lbl_weight_note.text(),
                         "权重 30 / 40 / 20 / 10 · 分项贡献可解释")
        turnover = copy.deepcopy(orig_overview)
        turnover["signal"] = {
            "score": 72.0, "state": "turnover", "tone": "turnover",
            "verdict": "疑似腾挪/做T · 代理判断", "desc": "", "caps": [],
            "components": {"V": 80.0, "F": 60.0, "P": 50.0, "C": 50.0},
        }
        view._overview = turnover
        view._render()
        self.assertEqual(view.comp_cards["F"].lbl_name.text(), "T 腾挪强度")
        self.assertEqual(view.lbl_weight_note.text(),
                         "权重 30 / 30 / 25 / 15 · 分项贡献可解释")
        share = copy.deepcopy(orig_overview)
        share["signal"] = {
            "score": 55.0, "state": "entry_watch", "tone": "entry_watch",
            "verdict": "份额异动 · 待量能确认", "desc": "",
            "caps": ["share_only"], "flags": ["share_only"],
            "components": {"V": 0.0, "F": 60.0, "P": 70.0, "C": 0.0},
        }
        view._overview = share
        view._render()
        self.assertEqual(view.lbl_state.text(), "份额异动")
        self.assertEqual(view.lbl_cap.text(), "提示：份额异动 · 待量能确认")
        self.assertFalse(view.lbl_cap.isHidden())
        view._overview = orig_overview
        view._render()
        self.assertNotEqual(view.card_amount.lbl_value.text(), "—")
        # 统一数据日：所有面板同日期；明暗双轨与判读卡
        self.assertEqual(view.chip_date.text(), "数据日期 2026-11-30 · 最新")
        self.assertEqual(view.chip_share.text(), "份额 已确认")
        self.assertEqual(view.lbl_cards_title.text(), "核心指标 · 数据日 2026-11-30")
        self.assertEqual(view.dual_track.panel_market.lbl_date.text(), "数据日 2026-11-30")
        self.assertEqual(view.dual_track.panel_market.lbl_badge.text(), "外盘−内盘")
        self.assertEqual(view.dual_track.panel_market.lbl_value.text(), "+6.4")
        self.assertEqual(view.dual_track.panel_share.lbl_date.text(), "数据日 2026-11-30")
        self.assertEqual(view.dual_track.panel_share.lbl_badge.text(), "已确认")
        self.assertIn("同日明暗对照", view.dual_track.lbl_cross_title.text())
        self.assertEqual(view.card_active.lbl_value.text(), "+6.4")
        self.assertEqual(view.rank_volume._body.count(), 2)
        self.assertEqual(view.rank_flow._body.count(), 2)
        self.assertEqual(view.rank_flow.lbl_title.text(), "资金申购排行榜")
        self.assertIn("份额净申购", view.rank_flow.lbl_meta.text())
        self.assertEqual(view.rank_market.lbl_title.text(), "明线资金排行榜")
        self.assertIn("主动净买入", view.rank_market.lbl_meta.text())
        self.assertEqual(view.rank_market._body.count(), 2)
        # 概览速览：核心 2 只；明细：核心 2 + 扩展 1 = 3 只
        self.assertEqual(view.snapshot_model.data_row_count(), 2)
        self.assertEqual(view.detail_model.data_row_count(), 3)
        # 切到来源页：覆盖卡片 + 来源卡片渲染
        view._goto_tab("source")
        app.processEvents()
        self.assertIn("日线", view.lbl_cov_summary.text())
        self.assertIn("份额", view.lbl_cov_summary.text())
        self.assertIn("可回看", view.lbl_cov_detail.text())
        self.assertEqual(view.btn_cov_backfill.text(), "批量回补历史…")
        self.assertGreaterEqual(len(view._source_cards), 5)
        # 点击榜单跳明细并选中
        view._goto_tab("overview")
        view._jump_to_detail("510300")
        self.assertEqual(view.tabs.currentIndex(), view._tab_index["detail"])
        self.assertEqual(view.detail_table.selected_symbol(), "510300")
        view.close()
        view.deleteLater()

    def test_overview_unified_date_pending_then_history_proxy(self):
        """统一数据日：最新页全部按今日(12-01)，份额待披露不借前一日；历史日(11-30)同日期对齐并用东财代理。"""
        dates = pd.bdate_range("2026-11-02", periods=21)
        ds = [d.strftime("%Y-%m-%d") for d in dates]
        lake = get_lake()
        # 份额异动：最后一日份额激增（+60 亿份 / +20 亿份），但成交额不放量（V=1.0）
        for code, base, amt0, nav, jump in (
                ("510300", 4.0, 100e8, 4.0, 60e8),
                ("159915", 2.0, 50e8, 2.0, 20e8)):
            closes = [base] * 21
            daily = pd.DataFrame({
                "date": dates, "open": closes, "high": closes, "low": closes,
                "close": closes, "volume": [1e8] * 21, "symbol": [code] * 21,
                "amount": [amt0] * 21, "pct": [0.0] * 21,
            })
            assert lake.save_data("etf_daily", code, daily)
            shares = [100e8 + i * 1e8 for i in range(20)] + [100e8 + 19e8 + jump]
            share_df = pd.DataFrame({
                "date": ds, "shares": shares, "nav": [nav] * 21,
                "nav_source": ["eastmoney"] * 21,
                "shares_source": ["sse" if code == "510300" else "szse"] * 21,
                "fetched_at": ["2026-12-22 20:00:00"] * 21,
            })
            assert lake.save_data("etf_share_daily", code, share_df)
        q_date = "2026-12-01"  # 最新数据日（行情快照日），份额尚未披露
        save_quotes({"updated_at": "2026-12-01 16:20:00", "quotes": {
            "510300": {"trade_date": q_date, "price": 4.02, "pct": 0.5,
                       "amount_yi": 200.0, "active_net_buy_yi": -10.0},
            "159915": {"trade_date": q_date, "price": 2.0, "pct": 0.0,
                       "amount_yi": 80.0, "active_net_buy_yi": -5.0},
        }})
        view = EtfFlowView(None)
        ov = view._overview
        # 1) 最新页全部按 12-01 对齐：份额待披露，四指标/榜单/明细均为 12-01
        self.assertEqual(ov.get("target_date"), q_date)
        self.assertTrue(ov.get("share_pending"))
        self.assertEqual((ov.get("signal") or {}).get("verdict"), "份额待披露")
        self.assertEqual(view.chip_date.text(), f"数据日期 {q_date} · 最新")
        self.assertEqual(view.chip_share.text(), "份额 待披露")
        self.assertFalse(view.btn_share_confirmed.isHidden())
        self.assertIn(ds[-1], view.btn_share_confirmed.text())
        self.assertEqual(view.lbl_cards_title.text(), f"核心指标 · 数据日 {q_date}")
        self.assertIn("份额待披露", view.lbl_cards_meta.text())
        self.assertEqual(view.card_amount.lbl_value.text(), "280.0")
        self.assertEqual(view.card_ratio.lbl_value.text(), "1.87")
        self.assertEqual(view.card_active.lbl_title.text(), "主动净买入")
        self.assertEqual(view.card_active.lbl_value.text(), "-15.0")
        self.assertIn("外盘−内盘", view.card_active.lbl_foot.text())
        self.assertEqual(view.card_pct.lbl_value.text(), "+0.36%")
        self.assertEqual(view.lbl_state.text(), "份额待披露")
        # 双轨：同一日期；明线有值，暗线待披露
        self.assertEqual(view.dual_track.panel_market.lbl_date.text(), f"数据日 {q_date}")
        self.assertEqual(view.dual_track.panel_market.lbl_badge.text(), "外盘−内盘")
        self.assertEqual(view.dual_track.panel_market.lbl_value.text(), "-15.0")
        self.assertEqual(view.dual_track.panel_share.lbl_date.text(), f"数据日 {q_date}")
        self.assertEqual(view.dual_track.panel_share.lbl_badge.text(), "待披露")
        self.assertEqual(view.dual_track.panel_share.lbl_value.text(), "—")
        cross_title = view.dual_track.lbl_cross_title.text()
        cross_desc = view.dual_track.lbl_cross_desc.text()
        self.assertIn("份额待披露", cross_title)
        self.assertIn("不借用前一交易日", cross_desc)
        self.assertIn(q_date, cross_desc)
        self.assertIn(q_date, view.lbl_detail_foot.text())
        # 三榜口径固定：资金申购榜（暗线）待披露为空；明线资金榜独立显示主动净买入
        self.assertEqual(ov.get("rank_flow_kind"), "share_pending")
        self.assertEqual(ov.get("rank_market_kind"), "active")
        self.assertEqual(view.rank_flow.lbl_title.text(), "资金申购排行榜")
        self.assertIn("份额待披露", view.rank_flow.lbl_meta.text())
        self.assertEqual(view.rank_flow._body.count(), 1)
        self.assertEqual(view.rank_flow._body.itemAt(0).widget().text(), "份额待披露，暂无申购排行")
        self.assertEqual(view.rank_market.lbl_title.text(), "明线资金排行榜")
        self.assertIn("主动净买入", view.rank_market.lbl_meta.text())
        self.assertEqual(view.rank_market._body.count(), 2)
        # 明细：所有列按 12-01；份额列待披露；主动净买入为 12-01 快照
        from ui.widgets.etf_flow_table import DETAIL_COLUMNS, format_cell
        specs = {c.key: c for c in DETAIL_COLUMNS}
        row = [it for it in view.detail_model.items() if it["symbol"] == "510300"][0]
        self.assertEqual(row.get("data_date"), q_date)
        self.assertTrue(row.get("share_pending"))
        self.assertEqual(format_cell(row, specs["active"]), "-10.00")
        self.assertEqual(format_cell(row, specs["flow"]), "待披露")
        self.assertEqual(format_cell(row, specs["shares"]), "待披露")
        self.assertEqual(row.get("active_net_buy_date"), q_date)
        # 历史弹窗：今天/最新数据日可直接查看，不标回补、不跳回 11-30
        dlg_dates = sorted(set(view._history_dates) | {view._latest_view_date})
        dlg = HistoryDateDialog(view, dlg_dates, current=None,
                                trading_dates=view._trading_dates,
                                calendar_dates=view._calendar_dates,
                                latest_view_date=view._latest_view_date)
        self.assertEqual(dlg.selected_date(), q_date)
        self.assertFalse(dlg.needs_backfill())
        self.assertEqual(dlg.btn_ok.text(), "查看最新")
        dlg._on_clicked(QDate(2026, 12, 1))
        self.assertEqual(dlg._resolved, q_date)
        self.assertFalse(dlg.needs_backfill())
        self.assertEqual(dlg.btn_ok.text(), "查看最新")
        dlg.deleteLater()
        # 2) 历史回看 11-30：份额异动（未放量）+ 无外盘历史、无代理 → 明线仅量价
        view._apply_history_date(ds[-1])
        self.assertEqual(view._as_of_date, ds[-1])
        self.assertEqual(view.btn_history.text(), "历史 · 11-30")
        ov_h = view._overview
        self.assertEqual(ov_h.get("target_date"), ds[-1])
        self.assertIn("share_only", (ov_h.get("signal") or {}).get("flags") or [])
        self.assertEqual(ov_h.get("market", {}).get("flow_kind"), "none")
        self.assertEqual(view.card_active.lbl_value.text(), "—")
        self.assertEqual(view.dual_track.panel_share.lbl_value.text(), "+280.0")
        self.assertEqual(view.dual_track.panel_share.lbl_badge.text(), "历史")
        self.assertIn("仅暗线评分", view.dual_track.lbl_cross_title.text())
        # 无明线资金源：资金申购榜仍有份额排行；明线资金榜为空并注明仅量价
        self.assertEqual(view.rank_flow.lbl_title.text(), "资金申购排行榜")
        self.assertIn("份额净申购", view.rank_flow.lbl_meta.text())
        self.assertEqual(view.rank_flow._body.count(), 2)
        self.assertEqual(view.rank_market.lbl_title.text(), "明线资金排行榜")
        self.assertIn("无主动净买入/主力资金历史源", view.rank_market.lbl_meta.text())
        self.assertEqual(view.rank_market._body.count(), 1)
        self.assertEqual(view.rank_market._body.itemAt(0).widget().text(),
                         "该日暂无明线资金排行（仅有量价）")
        # 3) 归档该日东财主力资金代理后重算：明线代理为负 → 份额异动盘面无主动买入确认（代理标注）
        from data.etf_flow_store import merge_moneyflow_history
        merge_moneyflow_history({
            "510300": {ds[-1]: {"main_net_yi": -10.0, "super_large_net_yi": -4.0,
                                "large_net_yi": -6.0, "medium_net_yi": 6.0,
                                "small_net_yi": 4.0, "main_ratio": -5.0}},
            "159915": {ds[-1]: {"main_net_yi": -5.0, "super_large_net_yi": -2.0,
                                "large_net_yi": -3.0, "medium_net_yi": 3.0,
                                "small_net_yi": 2.0, "main_ratio": -4.0}},
        })
        view.refresh_page()
        ov_p = view._overview
        self.assertEqual(ov_p.get("market", {}).get("flow_kind"), "em_main_proxy")
        self.assertEqual(view.card_active.lbl_title.text(), "主力净流入·代理")
        self.assertEqual(view.card_active.lbl_value.text(), "-15.0")
        self.assertIn("代理", view.card_active.lbl_foot.text())
        self.assertEqual(view.dual_track.panel_market.lbl_badge.text(), "主力代理")
        self.assertEqual(view.dual_track.panel_market.lbl_value.text(), "-15.0")
        self.assertIn("非外盘−内盘", view.dual_track.panel_market.lbl_sub.text())
        self.assertIn("盘面无主动买入确认", view.dual_track.lbl_cross_title.text())
        self.assertIn("一级市场申购/套利", view.dual_track.lbl_cross_desc.text())
        # 有代理：资金申购榜仍为份额净申购；明线资金榜标「代理·非外盘−内盘」
        self.assertIn("份额净申购", view.rank_flow.lbl_meta.text())
        self.assertEqual(view.rank_flow._body.count(), 2)
        self.assertIn("代理", view.rank_market.lbl_meta.text())
        self.assertIn("非外盘−内盘", view.rank_market.lbl_meta.text())
        self.assertEqual(view.rank_market._body.count(), 2)
        row_p = [it for it in view.detail_model.items() if it["symbol"] == "510300"][0]
        self.assertEqual(format_cell(row_p, specs["em_main"]), "-10.00")
        # 4) 选择今天/最新数据日 = 回到最新（按钮恢复「历史」）
        view._apply_history_date(q_date)
        self.assertIsNone(view._as_of_date)
        self.assertEqual(view._overview.get("target_date"), q_date)
        self.assertEqual(view.btn_history.text(), "历史")
        view.close()
        view.deleteLater()

    def test_history_dialog_and_history_mode(self):
        view = EtfFlowView(None)
        self.assertEqual(view.btn_history.text(), "历史")
        self.assertIn("2026-11-30", view._history_dates)
        self.assertNotIn("2026-11-02", view._history_dates)  # 无前一份额，不可回看

        dlg = HistoryDateDialog(view, view._history_dates, current=None)
        self.assertEqual(dlg.selected_date(), "2026-11-30")
        dlg.show()
        app.processEvents()
        dlg.grab()
        dlg.hide()
        # 选到周日：只向前回退到最近有数据的交易日
        dlg._on_clicked(QDate(2026, 11, 29))
        self.assertEqual(dlg._resolved, "2026-11-27")
        self.assertIn("向前回退", dlg.lbl_info.text())
        self.assertEqual(dlg.calendar.selectedDate().toString("yyyy-MM-dd"), "2026-11-27")
        self.assertTrue(dlg.btn_ok.isEnabled())
        # 早于本地可用范围：标记为需按需回补（C），不向后借数据
        dlg._on_clicked(QDate(2026, 11, 2))
        self.assertEqual(dlg._resolved, "2026-11-02")
        self.assertTrue(dlg.needs_backfill())
        self.assertEqual(dlg.btn_ok.text(), "回看并补历史")
        self.assertTrue(dlg.btn_ok.isEnabled())
        self.assertIn("后台回补", dlg.lbl_info.text())
        # 选本地有效日期并接受（不需要回补）
        dlg._on_clicked(QDate(2026, 11, 10))
        self.assertFalse(dlg.needs_backfill())
        self.assertEqual(dlg.btn_ok.text(), "回看")
        dlg._accept_selected()
        self.assertEqual(dlg.selected_date(), "2026-11-10")
        self.assertFalse(dlg.needs_backfill())
        dlg.deleteLater()
        # 本地范围外更早日期：确认后返回需回补标记
        dlg_bf = HistoryDateDialog(view, view._history_dates, current=None)
        dlg_bf._on_clicked(QDate(2026, 10, 15))
        self.assertEqual(dlg_bf._resolved, "2026-10-15")
        self.assertTrue(dlg_bf.needs_backfill())
        dlg_bf._accept_selected()
        self.assertEqual(dlg_bf.selected_date(), "2026-10-15")
        self.assertTrue(dlg_bf.needs_backfill())
        dlg_bf.deleteLater()
        # 本地范围内缺失的交易日 / 本地最新之后的交易日：都必须给出「回看并补历史」
        missing = HistoryDateDialog(
            view, ["2026-11-03", "2026-11-05"], current=None,
            trading_dates=["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"],
            calendar_dates=["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"])
        missing._on_clicked(QDate(2026, 11, 4))
        self.assertEqual(missing._resolved, "2026-11-04")
        self.assertTrue(missing.needs_backfill())
        self.assertEqual(missing.btn_ok.text(), "回看并补历史")
        missing._on_clicked(QDate(2026, 11, 6))
        self.assertEqual(missing._resolved, "2026-11-06")
        self.assertTrue(missing.needs_backfill())
        missing.deleteLater()
        # 本机交易日历明确为休市日：仍只向前回退，不触发回补
        holiday = HistoryDateDialog(
            view, ["2026-11-03", "2026-11-05"], current=None,
            trading_dates=[], calendar_dates=["2026-11-03", "2026-11-05"])
        holiday._on_clicked(QDate(2026, 11, 4))
        self.assertEqual(holiday._resolved, "2026-11-03")
        self.assertFalse(holiday.needs_backfill())
        self.assertEqual(holiday.btn_ok.text(), "回看")
        holiday.deleteLater()
        # 回到最新
        dlg2 = HistoryDateDialog(view, view._history_dates, current="2026-11-10")
        dlg2._accept_latest()
        self.assertIsNone(dlg2.selected_date())
        dlg2.deleteLater()
        # 批量回补入口：历史弹窗底部按钮请求后由页面转开批量弹窗
        dlg_batch = HistoryDateDialog(view, view._history_dates, current=None)
        self.assertEqual(dlg_batch.btn_batch.text(), "批量回补…")
        self.assertFalse(dlg_batch.wants_batch())
        dlg_batch._request_batch()
        self.assertTrue(dlg_batch.wants_batch())
        dlg_batch.deleteLater()

        # 页面历史模式：按钮文案、历史口径、明细/速览重算
        view._as_of_date = "2026-11-10"
        view.refresh_page()
        self.assertEqual(view.btn_history.text(), "历史 · 11-10")
        self.assertTrue(view._overview.get("is_history"))
        self.assertEqual(view._overview.get("target_date"), "2026-11-10")
        self.assertIsNone(view._overview["summary"]["active_net_buy_yi"])
        self.assertTrue(any("历史回看" in n for n in view._overview.get("notes") or []))
        self.assertEqual(view.detail_model.data_row_count(), 3)
        self.assertEqual(view.snapshot_model.data_row_count(), 2)

        # 请求日无数据时自动向前回退，按钮显示实际生效日
        view._as_of_date = "2026-11-29"
        view.refresh_page()
        self.assertEqual(view._as_of_date, "2026-11-27")
        self.assertEqual(view.btn_history.text(), "历史 · 11-27")

        # 刷新直接退出历史回看并回到最新（mock 后台 worker，避免联网）
        class _Sig:
            def connect(self, *args):
                pass

        class _FakeWorker:
            progress = _Sig()
            finished = _Sig()
            failed = _Sig()

            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

            def isRunning(self):
                return False

            def cancel(self):
                pass

            def wait(self, ms):
                pass

        with mock.patch("ui.views.etf_flow.EtfFlowRefreshWorker", _FakeWorker):
            view.start_refresh()
        self.assertIsNone(view._as_of_date)
        self.assertEqual(view.btn_history.text(), "历史")
        self.assertEqual(view._overview.get("target_date"), "2026-11-30")
        view._worker = None
        view.btn_refresh.setEnabled(True)

        # C 按需回补：后台 worker 状态切换（失败恢复 / 成功进入历史日期）
        class _FakeBackfillWorker:
            progress = _Sig()
            finished = _Sig()
            failed = _Sig()
            instances = []

            def __init__(self, pool=None, target_date="", lookback=45, parent=None):
                self.target_date = target_date
                self.lookback = lookback
                _FakeBackfillWorker.instances.append(self)

            def start(self):
                pass

            def isRunning(self):
                return False

            def cancel(self):
                pass

            def wait(self, ms):
                pass

        with mock.patch("ui.views.etf_flow.EtfFlowBackfillWorker", _FakeBackfillWorker):
            view.start_backfill("2026-10-15")
            self.assertEqual(view.btn_history.text(), "回补中…")
            self.assertFalse(view.btn_refresh.isEnabled())
            self.assertFalse(view.btn_history.isEnabled())
            self.assertEqual(_FakeBackfillWorker.instances[-1].target_date, "2026-10-15")
            view._on_backfill_failed("网络错误")
            self.assertTrue(view.btn_refresh.isEnabled())
            self.assertTrue(view.btn_history.isEnabled())
            self.assertEqual(view.btn_history.text(), "历史")
            self.assertIn("历史回补失败", view.lbl_tabs_meta.text())

            view.start_backfill("2026-10-15")
            view._on_backfill_finished({
                "ok": True, "start_date": "2026-09-01", "end_date": "2026-10-15",
                "share_ok": 3, "codes": 3,
            })
            self.assertEqual(view._as_of_date, "2026-10-15")
            self.assertEqual(view.btn_history.text(), "历史 · 10-15")
            self.assertIn("已回补历史", view.lbl_tabs_meta.text())
            self.assertTrue(view.btn_refresh.isEnabled())
        view._as_of_date = None
        view.refresh_page()
        view.close()
        view.deleteLater()

    def test_m2_trend_and_structure_tabs(self):
        view = EtfFlowView(None)
        self.assertEqual(view._tab_index["rescue"], 1)
        self.assertEqual(view._tab_index["cost"], 3)
        self.assertEqual(view._tab_index["structure"], 4)
        self.assertTrue(view._structure.get("ok"))
        self.assertTrue(view._trend.get("ok"))
        # ③ 资金结构：摘要卡 + 20 行逐日表 + 最新在上
        self.assertEqual(view.struct_table.rowCount(), 20)
        self.assertNotEqual(view.struct_card_amt.lbl_value.text(), "—")
        self.assertNotEqual(view.struct_card_net.lbl_value.text(), "—")
        self.assertEqual(view.struct_card_net.lbl_arrow.text(), "▲")
        self.assertEqual(view.struct_card_att.lbl_pill.text(), "▲ 持续净申购")
        self.assertIn("%", view.struct_card_ratio.lbl_value.text())
        self.assertFalse(view.struct_card_ratio.meter.isHidden())
        self.assertEqual(view.struct_card_ratio.meter._ratio is not None, True)
        # 表格单元格控件与最新标签/高亮样式存在
        self.assertIsNotNone(view.struct_table.cellWidget(0, 0))
        self.assertIsNotNone(view.struct_table.cellWidget(0, 2))
        self.assertIsNotNone(view.struct_table.cellWidget(0, 3))
        self.assertEqual(view.struct_table.rowHeight(0), 38)
        self.assertGreater(view.struct_table.height(), 700)
        # 历史回看时 20 日全景跟随所选日期且不泄漏未来
        view._as_of_date = "2026-11-10"
        view.refresh_page()
        self.assertEqual(view._structure.get("target_date"), "2026-11-10")
        self.assertTrue(all(r["date"] <= "2026-11-10"
                            for r in (view._structure.get("daily") or [])))
        view._as_of_date = None
        view.refresh_page()

        # ② 资金走势：摘要卡 + 归一化分组折线 + 可点选图例
        self.assertEqual(len(view._trend_view.get("series") or []), 4)
        self.assertNotEqual(view.trend_card_net.lbl_value.text(), "—")
        self.assertNotEqual(view.trend_card_amt.lbl_value.text(), "—")
        self.assertIn("%", view.trend_card_share.lbl_value.text())
        self.assertIn("沪深300合计", view.lbl_trend_groups.text())
        self.assertIn("基期", view.chip_trend_base.text())
        self.assertEqual(len(view.trend_chart._dates), len(view._trend.get("dates") or []))
        # 归一化基期=100
        first_series = view._trend_view["series"][0]
        self.assertAlmostEqual(first_series["values"][0], 100.0)
        # 区间切换：近 60 日只影响切片数量，基期随之变化
        view._on_trend_range("60")
        self.assertEqual(view._trend_range, 60)
        self.assertEqual(len(view._trend_view["dates"]), min(60, len(view._trend["dates"])))
        view._on_trend_range("all")
        self.assertEqual(view._trend_range, 0)
        # 图例点选隐藏 / 再点恢复
        view._toggle_trend_group("hs300")
        self.assertIn("hs300", view._trend_hidden)
        self.assertIn("hs300", view.trend_chart._hidden)
        view._toggle_trend_group("hs300")
        self.assertNotIn("hs300", view._trend_hidden)
        # 悬停读数
        view._on_trend_hover("2026-11-30", [("沪深300合计", "123.4", "#25458A")])
        self.assertIn("2026-11-30", view.lbl_trend_readout.text())
        self.assertIn("沪深300合计 123.4", view.lbl_trend_readout.text())
        view._on_trend_hover("", [])
        self.assertIn("移动鼠标", view.lbl_trend_readout.text())
        # 画布离屏绘制不报错（浅色/深色）
        view.trend_chart.resize(900, 340)
        view.trend_chart.grab()
        view._goto_tab("structure")
        view.struct_table.grab()
        set_theme("dark")
        view.apply_theme()
        view.trend_chart.grab()
        view.struct_table.grab()
        set_theme("light")
        view.apply_theme()

        # 分组编辑弹窗：新建/切换成分/改名/保存持久化；页面接线刷新
        pool = [{"symbol": p["code"], "name": p["name"], "index": p.get("index")}
                for p in (view._trend.get("pool") or [])]
        dlg = TrendGroupEditDialog(view._trend_groups, pool, parent=view)
        self.assertEqual(len(dlg._groups), 4)
        dlg._add_group()
        self.assertEqual(len(dlg._groups), 5)
        new_group = dlg._groups[-1]
        cnt = QLabel()
        dlg._toggle_code(new_group, "510300", True, cnt)
        self.assertEqual(new_group["codes"], ["510300"])
        self.assertEqual(cnt.text(), "1 只")
        new_group["name"] = "我的自定义分组"
        dlg._save()
        saved = dlg.saved_groups()
        self.assertEqual(len(saved), 5)
        self.assertEqual(saved[-1]["name"], "我的自定义分组")
        self.assertEqual(saved[-1]["codes"], ["510300"])
        self.assertEqual(len(load_trend_groups()), 5)
        dlg.deleteLater()
        with mock.patch("ui.views.etf_flow.TrendGroupEditDialog") as DlgCls:
            inst = DlgCls.return_value
            inst.exec.return_value = 1
            inst.saved_groups.return_value = saved
            view._edit_trend_groups()
        self.assertEqual(len(view._trend_groups), 5)
        self.assertEqual(len(view._trend_view.get("series") or []), 5)
        self.assertIn("分组已更新", view.lbl_tabs_meta.text())
        view.close()
        view.deleteLater()

    def test_detail_search_filter_collapse_and_dark_tokens(self):
        view = EtfFlowView(None)
        self.assertEqual(view.detail_model.data_row_count(), 3)
        # 搜索
        view.edit_search.setText("159915")
        app.processEvents()
        self.assertEqual(view.detail_model.data_row_count(), 1)
        self.assertEqual(view.detail_model.visible_items()[0]["symbol"], "159915")
        view.edit_search.clear()
        app.processEvents()
        self.assertEqual(view.detail_model.data_row_count(), 3)
        # 分组筛选
        view._on_group_filter("extended")
        self.assertEqual(view.detail_model.data_row_count(), 1)
        view._seg_buttons["all"].setChecked(True)
        view._on_group_filter("all")
        self.assertEqual(view.detail_model.data_row_count(), 3)
        # 分组折叠
        view.detail_model.toggle_group("core")
        self.assertEqual(view.detail_model.data_row_count(), 1)
        view.detail_model.toggle_group("core")
        self.assertEqual(view.detail_model.data_row_count(), 3)
        # 深色 token 预留：切换后可重刷 QSS 并绘制不报错
        set_theme("dark")
        view.apply_theme()
        self.assertIn(DARK.bg, view.styleSheet())
        view.gauge.grab()
        self.assertEqual(view.detail_model.data_row_count(), 3)
        set_theme("light")
        view.apply_theme()
        view.close()
        view.deleteLater()

    def test_backfill_dialog_and_range_worker(self):
        view = EtfFlowView(None)
        cov = dict(view._coverage or {})
        dlg = BackfillDialog(cov, parent=view)
        self.assertEqual(set(dlg.preset_buttons), {"missing", "1y", "3y", "all"})
        self.assertTrue(dlg.chk_nav.isChecked())
        self.assertEqual(dlg.selected_range(), (cov.get("missing_first"),
                                                 cov.get("missing_last") or cov.get("missing_first")))
        self.assertIn("待回补", dlg.lbl_cov_body.text())
        dlg.apply_preset("all")
        self.assertEqual(dlg.selected_range()[0], "2018-01-02")
        dlg.apply_preset("1y")
        self.assertEqual(dlg.selected_range()[1], cov.get("daily_end"))
        self.assertIn("上交所约", dlg.lbl_estimate.text())

        # 弹窗信号：开始 / 进度 / 完成 / 停止 / 失败
        starts, stops = [], []
        dlg.start_requested.connect(lambda a, b, n: starts.append((a, b, n)))
        dlg.stop_requested.connect(lambda: stops.append(1))
        dlg._on_start()
        self.assertTrue(dlg._running)
        self.assertEqual(len(starts), 1)
        self.assertTrue(dlg.btn_stop.isVisible() or not dlg.btn_start.isVisible())
        self.assertFalse(dlg.date_start.isEnabled())
        dlg.set_progress(3, 10, "上交所份额 2021-01-06")
        self.assertEqual(dlg.progress.maximum(), 10)
        self.assertEqual(dlg.progress.value(), 3)
        self.assertIn("上交所份额", dlg.lbl_status.text())
        after = dict(cov)
        after.update({"available_count": int(cov.get("available_count") or 0) + 5})
        dlg.set_finished({
            "ok": True, "start_date": "2021-01-04", "end_date": "2021-01-08",
            "trading_dates": 5, "sse_ok": 4, "sse_dates": 4, "szse_ok": 1,
            "szse_chunks": 1, "nav_codes_ok": 2, "share_rows_added": 10,
            "nav_rows_added": 4, "elapsed_s": 1.2,
            "coverage_before": cov, "coverage_after": after, "errors": {},
        })
        self.assertFalse(dlg._running)
        self.assertIn("回补完成", dlg.lbl_status.text())
        self.assertIn("回补完成", dlg.lbl_result.text())
        # 再次开始并停止/失败
        dlg._on_start()
        dlg._on_stop()
        self.assertEqual(len(stops), 1)
        self.assertIn("正在停止", dlg.lbl_status.text())
        dlg.set_failed("已取消批量回补")
        self.assertFalse(dlg._running)
        self.assertIn("回补未完成", dlg.lbl_status.text())
        # 无缺口展示
        no_missing = dict(cov)
        no_missing.update({"missing_days": 0, "available_count": 21,
                           "available_start": "2026-11-02",
                           "available_end": "2026-11-30"})
        dlg.set_coverage(no_missing)
        self.assertIn("待回补：无", dlg.lbl_cov_body.text())
        dlg._update_estimate()
        dlg.deleteLater()

        # 页面接线：start_range_backfill 启动 Worker，进度/完成/失败回调更新弹窗与页面
        class _Sig:
            def connect(self, *args):
                pass

        class _FakeRangeWorker:
            progress = _Sig()
            finished = _Sig()
            failed = _Sig()
            instances = []

            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs
                self.cancelled = False
                self.started = False
                _FakeRangeWorker.instances.append(self)

            def start(self):
                self.started = True

            def isRunning(self):
                return False

            def cancel(self):
                self.cancelled = True

            def wait(self, ms):
                pass

        dlg2 = BackfillDialog(view._coverage, parent=view)
        with mock.patch("ui.views.etf_flow.EtfFlowRangeBackfillWorker", _FakeRangeWorker):
            view.start_range_backfill("2021-01-04", "2021-01-08", False, dialog=dlg2)
            self.assertEqual(len(_FakeRangeWorker.instances), 1)
            self.assertTrue(_FakeRangeWorker.instances[0].started)
            self.assertEqual(_FakeRangeWorker.instances[0].kwargs.get("start_date"), "2021-01-04")
            self.assertFalse(_FakeRangeWorker.instances[0].kwargs.get("include_nav"))
            self.assertFalse(view.btn_history.isEnabled())
            self.assertFalse(view.btn_cov_backfill.isEnabled())
            view._on_range_progress(2, 5, "上交所份额")
            self.assertIn("上交所份额", dlg2.lbl_status.text())
            view._on_range_finished({
                "ok": True, "start_date": "2021-01-04", "end_date": "2021-01-08",
                "trading_dates": 5, "sse_ok": 4, "sse_dates": 4, "szse_ok": 0,
                "szse_chunks": 0, "nav_codes_ok": 0, "share_rows_added": 4,
                "nav_rows_added": 0, "elapsed_s": 0.2,
                "coverage_before": cov, "coverage_after": after, "errors": {},
            })
            self.assertTrue(view.btn_history.isEnabled())
            self.assertTrue(view.btn_cov_backfill.isEnabled())
            self.assertIn("回补完成", dlg2.lbl_result.text())
            # 失败路径
            view.start_range_backfill("2021-01-04", "2021-01-08", False, dialog=dlg2)
            view._on_range_failed("网络错误")
            self.assertIn("回补未完成", dlg2.lbl_status.text())
            self.assertTrue(view.btn_history.isEnabled())
        # 历史弹窗点击批量回补 → 页面转开批量弹窗
        with mock.patch("ui.views.etf_flow.HistoryDateDialog") as DlgCls, \
                mock.patch.object(view, "open_batch_backfill") as open_batch:
            inst = DlgCls.return_value
            inst.exec.return_value = 1
            inst.wants_batch.return_value = True
            view.open_history_dialog()
            open_batch.assert_called_once()
        dlg2.deleteLater()
        view.close()
        view.deleteLater()

    def test_trading_system_subpage_order_persisted(self):
        def make(tag):
            w = QWidget()
            w.setObjectName(f"page_{tag}")
            return w
        specs = [("a", "A 子页", lambda: make("a")),
                 ("b", "B 子页", lambda: make("b")),
                 ("c", "C 子页", lambda: make("c"))]
        v = TradingSystemView(None, subpages=specs)
        self.assertFalse(v.tabs.tabBar().isHidden())
        self.assertFalse(v.btn_manage.isHidden())
        self.assertEqual([v.tabs.tabText(i) for i in range(3)],
                         ["A 子页", "B 子页", "C 子页"])
        v.set_order(["c", "a", "b"])
        self.assertEqual([v.tabs.tabText(i) for i in range(3)],
                         ["C 子页", "A 子页", "B 子页"])
        self.assertEqual(preferences.get(PREF_KEY)["order"], ["c", "a", "b"])
        # 拖拽页签移动也要落盘
        v.tabs.tabBar().moveTab(0, 2)
        app.processEvents()
        self.assertEqual(preferences.get(PREF_KEY)["order"], ["a", "b", "c"])
        v.close()
        v.deleteLater()
        # 重新构造按偏好恢复
        v2 = TradingSystemView(None, subpages=specs)
        self.assertEqual([v2.tabs.tabText(i) for i in range(3)],
                         ["A 子页", "B 子页", "C 子页"])
        v2.close()
        v2.deleteLater()

    def test_trading_system_single_subpage_hides_tabbar(self):
        # ★2.43：默认已有两个子分类（国家队跟踪 + 指数估值），单子页隐藏页签栏用显式单页验证
        v = TradingSystemView(None, subpages=[
            ("etf_flow", "国家队跟踪", lambda: QWidget())])
        self.assertEqual(v.tabs.count(), 1)
        self.assertEqual(v.current_subpage_id(), "etf_flow")
        self.assertTrue(v.tabs.tabBar().isHidden())
        self.assertTrue(v.btn_manage.isHidden())
        v.close()
        v.deleteLater()

    def test_pool_dialog_default_and_save(self):
        dlg = PoolEditDialog(default_pool())
        self.assertEqual(dlg.table.rowCount(), 24)
        dlg.table.item(0, 3).setText("沪深300ETF-改名")
        dlg._save()
        pool = load_pool()
        self.assertEqual(len(pool), 24)
        self.assertEqual(pool[0]["name"], "沪深300ETF-改名")
        dlg.deleteLater()

    def test_cost_tab_readonly_rounds_members_and_boundary_dialog(self):
        from PyQt6.QtWidgets import QPushButton
        from ui.dialogs.etf_flow_round_editor import RoundBoundaryDialog

        view = EtfFlowView(None)
        view._goto_tab("cost")
        self.assertTrue(view._cost_loading)
        self.assertFalse(view._cost_loaded)
        self.assertFalse(view.lbl_cost_loading.isHidden())
        self.assertTrue(_wait_until(lambda: view._cost_loaded and not view._cost_loading))
        self.assertTrue(view.lbl_cost_loading.isHidden())
        self.assertTrue(view._cost_loaded)
        self.assertTrue(view._cost_data.get("ok"), view._cost_data.get("reason"))
        # 成本页只显示数据：全局编辑池隐藏；无成员/持仓编辑按钮
        self.assertTrue(view.btn_pool.isHidden())
        self.assertEqual(view.tabs.tabText(view.tabs.currentIndex()), "成本跟踪")
        self.assertIsNotNone(view.btn_cost_adjust)
        cost_tab_widget = view.tabs.widget(view._tab_index["cost"])
        for btn in cost_tab_widget.findChildren(QPushButton):
            txt = btn.text()
            self.assertNotIn("编辑成员", txt)
            self.assertNotIn("编辑池", txt)
        # 汇总卡/轮次条/时间轴/表格已渲染
        self.assertNotEqual(view.cost_kpi_inflow.lbl_value.text(), "—")
        self.assertNotEqual(view.cost_kpi_value.lbl_value.text(), "—")
        self.assertNotEqual(view.cost_kpi_pnl.lbl_value.text(), "—")
        self.assertIn("%", view.cost_kpi_dev.lbl_value.text())
        self.assertTrue(view._cost_data.get("rounds"))
        self.assertEqual(view.cost_table._expanded, set())
        self.assertEqual(view.cost_table._rows_lay.count() > 0, True)
        # 日线图：默认聚焦选中轮；缩放到别处后仍可双击/聚焦回到选中轮
        chart = view.cost_daily_chart
        # 左上角快照注释 + 图例 + 分位色带 + 右上角紧凑叠加开关
        snap_text = view.lbl_cost_chart_snap.text()
        self.assertIn("累计净流入", snap_text)
        self.assertIn("区间分位", snap_text)
        self.assertIn("区间均值", snap_text)
        legend_texts = [str(it.get("text") or "") for it in view.cost_legend.items()]
        self.assertIn("全池累计净流入（亿元 · 左轴）", legend_texts)
        self.assertIn("中证全指（右轴）", legend_texts)
        for band_lbl in ("极低", "较低", "中性", "较高", "极高"):
            self.assertIn(band_lbl, legend_texts)
        self.assertIsNotNone(chart._bands)
        for key in ("p10", "p30", "p70", "p90"):
            self.assertIsNotNone(chart._bands.get(key))
        self.assertTrue(view.btn_cost_benchmark.isChecked())
        self.assertTrue(chart.has_benchmark())
        self.assertTrue(chart._bench_enabled)
        view.btn_cost_benchmark.setChecked(False)
        app.processEvents()
        self.assertFalse(chart._bench_enabled)
        legend_off = [str(it.get("text") or "") for it in view.cost_legend.items()]
        self.assertNotIn("中证全指（右轴）", legend_off)
        view.btn_cost_benchmark.setChecked(True)
        app.processEvents()
        self.assertTrue(chart._bench_enabled)
        sel = view._cost_data.get("selected_round") or {}
        s_i = chart._index_of(str(sel.get("start") or ""))
        e_i = chart._index_of(str(sel.get("end") or ""))
        self.assertTrue(chart._view_lo <= s_i <= e_i <= chart._view_hi)
        old_span = chart._span()
        mid = (chart._view_lo + chart._view_hi) // 2
        chart._set_view(mid, mid + 5)
        chart._focus_selected()
        self.assertEqual(chart._view_lo <= s_i <= e_i <= chart._view_hi, True)
        self.assertGreaterEqual(chart._span(), old_span - 5)
        # 展开成员：成员全部铺开（无嵌套表格/内部滚动），只读无编辑入口
        view.cost_table.toggle("沪深300")
        self.assertIn("沪深300", view.cost_table._expanded)
        self.assertTrue(any(
            type(w).__name__ == "QFrame" and w.objectName() == "EtfCostMemberPanel"
            for w in view.cost_table.findChildren(QWidget)))
        from PyQt6.QtWidgets import QTableWidget
        self.assertEqual(len(view.cost_table.findChildren(QTableWidget)), 0)
        member_rows = [w for w in view.cost_table.findChildren(QWidget)
                       if w.objectName() == "EtfCostMemberRow"]
        self.assertGreaterEqual(len(member_rows), 1)
        self.assertGreaterEqual(member_rows[0].height(), 20)
        # 轮次切换：当前只有 1 轮时前后按钮禁用；再次切到同一轮正常重算
        order = view._cost_round_order()
        self.assertTrue(order)
        view._on_cost_round_selected(order[-1])
        self.assertTrue(_wait_until(lambda: not view._cost_loading))
        self.assertTrue(view._cost_data.get("ok"))
        # 返回其他页签后编辑池按钮恢复
        view._goto_tab("overview")
        app.processEvents()
        self.assertFalse(view.btn_pool.isHidden())

        # 调整轮次边界弹窗：曲线数据/拖动读值/恢复自动/保存结果
        dlg = RoundBoundaryDialog(view._cost_data,
                                  selected_index=view._cost_selected_round)
        self.assertGreater(len(dlg.curve_widget._dates), 0)
        self.assertTrue(dlg.curve_widget.boundaries()[0])
        dlg._on_reset()
        self.assertTrue(dlg._pending_reset)
        dlg._on_save()
        self.assertIsNotNone(dlg.result_data)
        self.assertTrue(dlg.result_data.get("reset"))
        dlg.deleteLater()

        # 轮次边界弹窗新能力：缩放平移、拆分/合并（轮次数可变）、拖动分界、v2 分区结果
        dlg2 = RoundBoundaryDialog(view._cost_data,
                                   selected_index=view._cost_selected_round)
        cw = dlg2.curve_widget
        n_dates = len(cw._dates)
        self.assertGreater(n_dates, 10)
        before_n = len(cw.rounds())
        self.assertGreaterEqual(before_n, 1)
        # 缩放/平移/全览
        cw._set_view(3, min(n_dates - 1, 12))
        self.assertEqual(cw._view_lo, 3)
        self.assertLess(cw._view_hi, n_dates)
        cw.fit_all()
        self.assertEqual((cw._view_lo, cw._view_hi), (0, n_dates - 1))
        # 拆分所选 → 轮次数 +1；与下一轮合并 → 恢复
        dlg2._select_round(1)
        self.assertTrue(cw.can_split())
        dlg2._on_split()
        self.assertEqual(len(cw.rounds()), before_n + 1)
        self.assertEqual(len(dlg2._pick_buttons), before_n + 1)
        self.assertTrue(cw.can_merge_next())
        dlg2._on_merge_next()
        self.assertEqual(len(cw.rounds()), before_n)
        # 拆分后拖动分界（保持相邻轮至少 1 个交易日）
        dlg2._select_round(1)
        dlg2._on_split()
        s0, e0 = cw._ranges[0]
        new_cut = min(e0 - 1, max(s0 + 1, (s0 + e0) // 2))
        if new_cut != cw._ranges[0][1]:
            self.assertTrue(cw.move_boundary(0, new_cut))
            self.assertEqual(cw._ranges[0][1], new_cut)
            self.assertEqual(cw._ranges[1][0], new_cut)
        dlg2._on_save()
        self.assertIsNotNone(dlg2.result_data)
        self.assertFalse(dlg2.result_data.get("reset"))
        self.assertGreaterEqual(len(dlg2.result_data.get("rounds") or []), 1)
        dlg2.deleteLater()

        # 深色 token 重建不崩溃且重新渲染
        set_theme("dark")
        view.apply_theme()
        self.assertTrue(view._cost_loaded)
        self.assertNotEqual(view.cost_table._cost.get("groups"), None)
        set_theme("light")
        view.apply_theme()
        view.close()
        view.deleteLater()

    def test_cost_rescue_background_load_worker_signals(self):
        """★2.59 阶段 B：成本/救市后台加载 Worker 成功与失败信号。"""
        ok_cost = {"ok": True, "rounds": [], "selected_index": 1,
                   "rule_version": "etf_cost_rules_v1", "cost": {}}
        with mock.patch.object(worker_mod, "load_cost_page_data",
                               return_value=ok_cost) as fn:
            got, errs = [], []
            w = CostPageLoadWorker(pool=[], as_of_date=None, round_index=None)
            w.finished.connect(got.append)
            w.failed.connect(errs.append)
            w.start()
            self.assertTrue(w.wait(3000))
            app.processEvents()
            self.assertEqual(errs, [])
            self.assertEqual(got, [ok_cost])
            fn.assert_called_once()
        with mock.patch.object(worker_mod, "load_cost_page_data",
                               side_effect=RuntimeError("cost boom")):
            errs2 = []
            w2 = CostPageLoadWorker()
            w2.failed.connect(errs2.append)
            w2.start()
            self.assertTrue(w2.wait(3000))
            app.processEvents()
            self.assertEqual(errs2, ["cost boom"])
        ok_rescue = {"ok": True, "series": [], "table_episodes": [],
                     "pool": {"count": 1}}
        with mock.patch.object(worker_mod, "load_rescue_page_data",
                               return_value=ok_rescue) as fn2:
            got2, errs3 = [], []
            w3 = RescuePageLoadWorker(as_of="")
            w3.finished.connect(got2.append)
            w3.failed.connect(errs3.append)
            w3.start()
            self.assertTrue(w3.wait(3000))
            app.processEvents()
            self.assertEqual(errs3, [])
            self.assertEqual(got2, [ok_rescue])
            fn2.assert_called_once()
        with mock.patch.object(worker_mod, "load_rescue_page_data",
                               side_effect=RuntimeError("rescue boom")):
            errs4 = []
            w4 = RescuePageLoadWorker()
            w4.failed.connect(errs4.append)
            w4.start()
            self.assertTrue(w4.wait(3000))
            app.processEvents()
            self.assertEqual(errs4, ["rescue boom"])

    def test_rescue_tab_async_loading_state(self):
        """★2.59 阶段 B：救市页首次进入走后台加载，显示轻量加载态后回主线程渲染。"""
        with mock.patch.dict(os.environ, {"JIAN_RESCUE_AUTO_REFRESH": "0"}):
            view = EtfFlowView(None)
            view._goto_tab("rescue")
            self.assertTrue(view._rescue_loading)
            self.assertFalse(view._rescue_loaded)
            self.assertFalse(view.lbl_rescue_loading.isHidden())
            self.assertTrue(_wait_until(
                lambda: view._rescue_loaded and not view._rescue_loading))
            self.assertTrue(view.lbl_rescue_loading.isHidden())
            self.assertTrue(view._rescue_loaded)
            self.assertFalse(view._rescue_loading)
            # 本夹具无两融缓存：允许 ok=False，但必须已回主线程完成渲染
            self.assertIn("ok", view._rescue_data)
            view.close()
            view.deleteLater()


if __name__ == "__main__":
    unittest.main()
