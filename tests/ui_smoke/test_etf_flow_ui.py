"""ETF-FLOW-TOPIC M1 UI 冒烟：交易系统子分类排序、国家队跟踪页、池编辑。"""
from __future__ import annotations

import os
import tempfile
import unittest

import pandas as pd
from PyQt6.QtWidgets import QApplication, QWidget

from config import settings
from core.preferences import DEFAULTS, preferences
from data.etf_flow_contracts import default_pool
from data.etf_flow_store import (load_pool, save_pool, save_quotes,
                                 save_source_receipts)
from data.market_db import get_lake
from ui.dialogs.etf_flow_pool import PoolEditDialog
from ui.theme import set_theme
from ui.views.etf_flow import EtfFlowView
from ui.views.trading_system import PREF_KEY, TradingSystemView

app = QApplication.instance() or QApplication([])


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

    def test_etf_flow_view_renders_overview_detail_source(self):
        view = EtfFlowView(None)
        self.assertEqual([view.tabs.tabText(i) for i in range(3)],
                         ["概览", "成分明细", "数据来源"])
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
        self.assertEqual(view.lbl_verdict.text(), "小幅异动")
        self.assertNotEqual(view.card_amount.lbl_value.text(), "—")
        self.assertGreater(view.rank_volume._body.count(), 0)
        self.assertGreater(view.rank_flow._body.count(), 0)
        # 概览速览：核心 2 只；明细：核心 2 + 扩展 1 = 3 只
        self.assertEqual(view.snapshot_model.data_row_count(), 2)
        self.assertEqual(view.detail_model.data_row_count(), 3)
        # 切到来源页：来源卡片渲染
        view.tabs.setCurrentIndex(2)
        app.processEvents()
        self.assertGreaterEqual(len(view._source_cards), 5)
        # 点击榜单跳明细并选中
        view.tabs.setCurrentIndex(0)
        view._jump_to_detail("510300")
        self.assertEqual(view.tabs.currentIndex(), 1)
        self.assertEqual(view.detail_table.selected_symbol(), "510300")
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
        self.assertIn("#0D1117", view.styleSheet())
        view.gauge.grab()
        self.assertEqual(view.detail_model.data_row_count(), 3)
        set_theme("light")
        view.apply_theme()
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
        v = TradingSystemView(None)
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


if __name__ == "__main__":
    unittest.main()
