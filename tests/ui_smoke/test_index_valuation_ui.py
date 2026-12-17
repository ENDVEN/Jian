"""指数估值 · 交易系统子分类主列表 UI 冒烟（★2.43）。"""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

import pandas as pd
from PyQt6.QtWidgets import QApplication

from config import settings
from core.preferences import DEFAULTS, preferences
from data import index_registry
from data.index_valuation_service import IndexValuationService
from data.market_db import get_lake
from data.portfolio_store import PortfolioStore, members_from_entries, new_portfolio
from data.watchlist_store import WatchlistStore, make_entry
from ui.theme import set_theme
from ui.views.index_valuation import IndexValuationView
from ui.views.trading_system import PREF_KEY, TradingSystemView

app = QApplication.instance() or QApplication([])


def _fake_blocks():
    regs = index_registry.all_indices()
    by_cat = {k: [] for k in index_registry.INDEX_CATEGORY_KEYS}
    for i, reg in enumerate(regs):
        code = reg["code"]
        na = code == "000832.CSI"
        raw = {
            "code": code, "name": reg["name"],
            "pe": 0 if na else round(10 + (i % 30), 2),
            "pe_pct": 0 if na else float((i * 7) % 100),
            "pb": 0 if na else round(1.0 + (i % 9) * 0.2, 2),
            "pb_pct": 0 if na else float((i * 11) % 100),
            "xilv": 0 if na else round(1.0 + (i % 5) * 0.5, 2),
            "xilv_pct": 0 if na else float((i * 13) % 100),
            "roe": None if na else round(0.05 + (i % 10) * 0.01, 4),
            "ytd": round(-20 + (i % 17) * 1.5, 2),
            "recommand": "pb" if code == "000811.CSI" else "",
            "insufficient": code == "HSTECH.HI",
            "start_date": "2020-07-27" if code == "HSTECH.HI" else "",
            "stale": code == "8841101.WI",
            "update_time": "2026-05-15" if code == "8841101.WI" else "2026-12-17",
            "not_applicable": na,
            "desc": "估值不适用" if na else "中性",
        }
        for key in reg["category_keys"]:
            if key in by_cat:
                by_cat[key].append(dict(raw))
    return [{"key": k, "rows": by_cat[k]} for k in index_registry.INDEX_CATEGORY_KEYS]


class _FakeProvider:
    def fetch_categories(self):
        return _fake_blocks()


class TestIndexValuationUI(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_path = preferences.path
        self._old_data = dict(preferences._data)
        self._old_env = {k: os.environ.get(k) for k in (
            "JIAN_AUTO_DAILY", "JIAN_AUTO_INDEX_VALUATION")}
        os.environ["JIAN_AUTO_DAILY"] = "0"
        os.environ["JIAN_AUTO_INDEX_VALUATION"] = "0"
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_idx_ui_")
        settings.USER_DATA_DIR = self._tmp.name
        preferences.path = os.path.join(self._tmp.name, "preferences.json")
        preferences._data = dict(DEFAULTS)
        set_theme("light")
        self.now = datetime(2026, 12, 17, 18, 0, 0)
        self.svc = IndexValuationService(provider=_FakeProvider(),
                                         now_fn=lambda: self.now)
        self.svc.refresh(now=self.now)
        # 自选 + 组合 + 今年收益的本地日线
        lake = get_lake()
        dates = pd.to_datetime(["2025-12-31", "2026-12-17"])
        for zone, sym, closes in (("etf_daily", "510300", [4.0, 4.4]),
                                   ("kline_daily", "600519", [100.0, 90.0])):
            df = pd.DataFrame({
                "date": dates, "open": closes, "high": closes, "low": closes,
                "close": closes, "volume": [1000.0, 1000.0],
            })
            self.assertTrue(lake.save_data(zone, sym, df))
        wl = WatchlistStore()
        wl.entries = [make_entry("510300", "沪深300ETF"), make_entry("600519", "贵州茅台")]
        wl.save()
        ps = PortfolioStore()
        ps.save(new_portfolio("我的核心组合", members=members_from_entries(
            [{"symbol": "510300", "name": "沪深300ETF"}, {"symbol": "600519", "name": "贵州茅台"}])))
        self.view = IndexValuationView(None, service=self.svc, auto_load=True)

    def tearDown(self):
        self.view.shutdown()
        self.view.close()
        self.view.deleteLater()
        set_theme("light")
        settings.USER_DATA_DIR = self._old_dir
        preferences.path = self._old_path
        preferences._data = self._old_data
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    @staticmethod
    def _wait(cond, timeout: float = 12.0) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        app.processEvents()
        return bool(cond())

    def test_main_table_default_and_chrome(self):
        model = self.view.table.model()
        self.assertEqual(model.columnCount(), 9)
        labels = [c.label for c in model.columns()]
        self.assertEqual(labels, ["指数", "最新PE", "PE分位(近10年)", "最新PB", "PB分位",
                                  "股息率", "股息率分位", "ROE", "今年收益"])
        self.assertEqual(model.rowCount(), 13)
        self.assertEqual(model.sort_key(), "pe_pct")
        self.assertTrue(model.sort_asc())
        self.assertEqual(model.color_anchor(), "pe_pct")
        rows = model.data_rows()
        self.assertEqual(len(rows), 13)
        pcts = [r["pe_pct"] for r in rows]
        self.assertEqual(pcts, sorted(pcts))
        self.assertEqual(self.view.chip_date.text(), "数据截至 2026-12-17")
        self.assertEqual(self.view.chip_count.text(), "指数 190 只 · 分类 201 项")
        self.assertIn("来源 参考站接口 ·", self.view.chip_source.text())
        self.assertTrue(self.view.lbl_status.isHidden())
        self.assertEqual(self.view._counts["jx"], 13)
        self.assertEqual(self.view._counts["zx"], 2)
        self.assertEqual(self.view._counts["zuhe"], 1)
        self.assertEqual(self.view._category, "jx")
        self.assertTrue(self.view._pills["jx"].is_active())
        # 今年收益沿用软件约定：正 up(绿) / 负 down(红)
        row = rows[0]
        cell = model.index(0, 8)
        self.assertEqual(cell.data(), model.data(cell))
        self.view.apply_theme()
        set_theme("dark")
        self.view.apply_theme()
        set_theme("light")
        self.view.apply_theme()

    def test_dynamic_coloring_follows_sort_column(self):
        model = self.view.table.model()
        self.assertEqual(model.color_anchor(), "pe_pct")
        # 点 PB分位 → 默认升序，着色切到 PB分位
        self.view.table._on_header_clicked(4)
        self.assertEqual(model.sort_key(), "pb_pct")
        self.assertTrue(model.sort_asc())
        self.assertEqual(model.color_anchor(), "pb_pct")
        self.assertIn("PB分位", self.view.lbl_tb_right.text())
        # 再点同列 → 降序，着色仍为 PB分位
        self.view.table._on_header_clicked(4)
        self.assertFalse(model.sort_asc())
        self.assertEqual(model.color_anchor(), "pb_pct")
        # 点 ROE → 不清分位着色
        self.view.table._on_header_clicked(7)
        self.assertEqual(model.sort_key(), "roe")
        self.assertFalse(model.sort_asc())        # ROE 默认降序
        self.assertIsNone(model.color_anchor())
        self.assertIn("不参与估值着色", self.view.lbl_tb_right.text())
        # 点最新PE → 返回 PE分位着色，默认升序
        self.view.table._on_header_clicked(1)
        self.assertEqual(model.sort_key(), "pe")
        self.assertTrue(model.sort_asc())
        self.assertEqual(model.color_anchor(), "pe_pct")
        # 点股息率 → 默认降序（越高越便宜在前），着色切到股息率分位
        self.view.table._on_header_clicked(5)
        self.assertEqual(model.sort_key(), "xilv")
        self.assertFalse(model.sort_asc())
        self.assertEqual(model.color_anchor(), "xilv_pct")
        # 空值排最后
        rows = model.data_rows()
        vals = [r.get("xilv") for r in rows]
        self.assertNotIn(None, vals[:len(vals) - 1] if None in vals else vals)

    def test_category_search_and_lazy_tabs(self):
        model = self.view.table.model()
        self.view._on_category_clicked("hy")
        self.assertEqual(self.view._category, "hy")
        self.assertEqual(len(model.data_rows()), 94)
        self.assertTrue(self.view._pills["hy"].is_active())
        self.assertFalse(self.view._pills["jx"].is_active())
        # 搜索
        self.view.search.setText("通信")
        app.processEvents()
        filtered = model.data_rows()
        self.assertGreaterEqual(len(filtered), 1)
        self.assertLess(len(filtered), 94)
        self.assertTrue(all("通信" in r["name"] or "通信" in r["code"] for r in filtered))
        self.assertIn("筛选出", self.view.lbl_tb_note.text())
        # 切分类清空搜索并恢复默认排序
        self.view._on_category_clicked("jx")
        self.assertEqual(self.view.search.text(), "")
        self.assertEqual(len(model.data_rows()), 13)
        self.assertEqual(model.sort_key(), "pe_pct")

        # 组合：仅列表 + 今年收益，估值列全为 —
        self.view._on_category_clicked("zuhe")
        combos = model.data_rows()
        self.assertEqual(len(combos), 1)
        self.assertEqual(combos[0]["kind"], "portfolio")
        self.assertEqual(model.sort_key(), "ytd")
        self.assertFalse(model.sort_asc())
        self.assertAlmostEqual(combos[0]["ytd"], 0.0, places=4)  # 等权 510300(+10%)/600519(-10%)
        self.assertEqual(model.index(0, 1).data(), "—")
        self.assertEqual(model.index(0, 8).data(), "0.00%")
        self.assertIn("自算", self.view.lbl_foot_note.text())

        # 自选：复用自选列表，仅列表 + 今年收益
        self.view._on_category_clicked("zx")
        watch = model.data_rows()
        self.assertEqual(len(watch), 2)
        self.assertTrue(all(r["kind"] == "watch" for r in watch))
        self.assertEqual(model.sort_key(), "ytd")
        names = [r["name"] for r in watch]
        self.assertEqual(names, ["沪深300ETF", "贵州茅台"])
        self.assertEqual(model.index(0, 1).data(), "—")

    def test_watch_and_portfolio_self_calc_ui(self):
        """补齐不复权日线 + 季度财报后：自选/组合行显示本地自算 PE/PB/ROE。"""
        lake = get_lake()
        self.now_raw = datetime(2026, 12, 18, 10, 0, 0)
        reports = [
            ("2025-09-30", 1.0, 8.0), ("2025-12-31", 2.0, 9.0),
            ("2026-03-31", 0.6, 9.0), ("2026-06-30", 1.2, 9.0),
            ("2026-09-30", 1.8, 9.0),
        ]
        for rd, eps, bps in reports:
            df = pd.DataFrame([{
                "symbol": "600519", "name": "贵州茅台", "report_date": rd,
                "announce_date": rd, "eps": eps, "net_assets_ps": bps, "roe": 12.5,
                "source": "test", "fetched_at": "2026-10-25",
            }])
            self.assertTrue(lake.save_data("fin_report", rd, df))
        raw = pd.DataFrame({
            "date": ["2026-12-17"], "open": [29.5], "high": [30.5],
            "low": [29.0], "close": [30.0], "volume": [1000.0],
        })
        self.assertTrue(lake.save_data("kline_daily_raw", "600519", raw))
        self.view.refresh_page()
        # 自选：600519 展示自算值；ETF 510300 保持「—」
        self.view._on_category_clicked("zx")
        app.processEvents()
        model = self.view.table.model()
        rows = {r["code"]: r for r in model.data_rows()}
        row = rows["600519"]
        self.assertEqual(row["valuation_source"], "self_calc")
        self.assertFalse(row["not_applicable"])
        self.assertAlmostEqual(row["pe"], 30.0 / 2.8)
        self.assertAlmostEqual(row["pb"], 30.0 / 9.0)
        idx = next(i for i, r in enumerate(model.data_rows()) if r["code"] == "600519")
        self.assertNotEqual(model.index(idx, 1).data(), "—")
        self.assertEqual(model.index(idx, 1).data(), f"{30.0 / 2.8:.2f}")
        self.assertEqual(rows["510300"]["pe"], None)
        # 组合：仅 600519 有效（510300 剔除）→ 组合估值=600519 自算值
        self.view._on_category_clicked("zuhe")
        app.processEvents()
        combos = model.data_rows()
        self.assertEqual(len(combos), 1)
        c1 = combos[0]
        self.assertEqual(c1["valuation_source"], "self_calc")
        self.assertAlmostEqual(c1["pe"], 30.0 / 2.8, places=6)
        self.assertAlmostEqual(c1["pb"], 30.0 / 9.0, places=6)
        self.assertIn("自算", self.view.lbl_foot_note.text())
        # 悬浮提示说明自算口径
        from ui.widgets.index_val_table import row_tooltip
        tip = row_tooltip(c1, "name")
        self.assertIn("本地个股自算", tip)

    def test_row_click_detail_and_back(self):
        model = self.view.table.model()
        first = model.row_at(0)
        self.view.table._on_clicked(model.index(0, 0))
        self.assertIs(self.view.stack.currentWidget(), self.view.detail)
        self.assertIn(first["name"], self.view.detail.hero.lbl_name.text())
        self.assertEqual(self.view.detail.hero.lbl_code.text(), first["code"])
        self.view.detail.btn_back.click()
        self.assertIs(self.view.stack.currentWidget(), self.view._list_page)
        self.assertEqual(self.view._category, "jx")
        self.assertEqual(len(model.data_rows()), 13)
        # 非指数（自选/组合）仍走详情占位
        self.view._on_row_clicked({"kind": "watch", "code": "510300",
                                   "name": "沪深300ETF"})
        self.assertIs(self.view.stack.currentWidget(), self.view.placeholder)
        self.view.placeholder.btn_back.click()
        self.assertIs(self.view.stack.currentWidget(), self.view._list_page)

    def test_portfolio_row_jumps_to_portfolio_detail(self):
        class _FakePortfolioPage:
            def __init__(self):
                self.calls = []

            def open_portfolio(self, portfolio_id="", name=""):
                self.calls.append((portfolio_id, name))
                return True

        class _FakeWin:
            def __init__(self):
                self.page_portfolio = _FakePortfolioPage()
                self.switched = []

            def switch_to(self, key):
                self.switched.append(key)

            def page_if_built(self, key):
                return None

        win = _FakeWin()
        self.view.main_win = win
        self.view._on_category_clicked("zuhe")
        app.processEvents()
        rows = self.view.model.data_rows()
        self.assertEqual(len(rows), 1)
        p = rows[0]
        self.assertTrue(p.get("portfolio_id"))
        self.view._on_row_clicked(p)
        self.assertEqual(win.page_portfolio.calls,
                         [(p["portfolio_id"], p["name"])])
        self.assertEqual(win.switched, ["portfolio"])
        # 组合不再走空白占位页
        self.assertIsNot(self.view.stack.currentWidget(), self.view.placeholder)
        # 自选股仍保留空白占位页（不跳行情）
        self.view._on_row_clicked({"kind": "watch", "code": "600519",
                                   "name": "贵州茅台"})
        self.assertIs(self.view.stack.currentWidget(), self.view.placeholder)
        self.assertIn("价值投资 F10", self.view.placeholder.lbl_title.text())
        self.assertIn("F10", self.view.placeholder.lbl_body.text())

    def test_portfolio_view_open_portfolio_selects_detail(self):
        from ui.views.portfolio_view import PortfolioView
        p = PortfolioStore().list()[0]
        pv = PortfolioView(None)
        try:
            self.assertTrue(pv.open_portfolio(portfolio_id=p["id"]))
            self.assertEqual(pv._current, p["id"])
            self.assertFalse(pv.detail.isHidden())
            self.assertTrue(pv.open_portfolio(name=p["name"]))
            self.assertEqual(pv._current, p["id"])
            self.assertFalse(pv.open_portfolio(name="不存在的组合"))
        finally:
            pv.close()
            pv.deleteLater()

    def test_help_and_ingest_into_trading_system(self):
        self.view.open_help()
        self.assertIsNotNone(self.view._help_dialog)
        self.assertTrue(self.view._help_dialog.isVisible())
        self.view._help_dialog.close()

        ts = TradingSystemView(None)
        try:
            names = [ts.tabs.tabText(i) for i in range(ts.tabs.count())]
            self.assertEqual(names, ["国家队跟踪", "指数估值"])
            self.assertEqual(ts.current_subpage_id(), "etf_flow")
            self.assertFalse(ts.tabs.tabBar().isHidden())
            self.assertFalse(ts.tabs.tabBar().drawBase())   # ★2.43 去掉顶部基线“方框”
            self.assertIsNotNone(ts.index_valuation_view)
            # 默认顺序：指数估值排第 2；可调整并持久化
            ts.set_order(["index_valuation", "etf_flow"])
            self.assertEqual([ts.tabs.tabText(i) for i in range(2)],
                             ["指数估值", "国家队跟踪"])
            self.assertEqual(preferences.get(PREF_KEY)["order"],
                             ["index_valuation", "etf_flow"])
            self.assertEqual(ts.index_valuation_view.chip_count.text(),
                             "指数 190 只 · 分类 201 项")
        finally:
            ts.shutdown()
            ts.deleteLater()

    def _blocks_on_day(self, day: str):
        blocks = _fake_blocks()
        for block in blocks:
            for row in block["rows"]:
                row["update_time"] = day
        return blocks

    def test_open_shows_cache_then_auto_refreshes_in_background(self):
        blocks = self._blocks_on_day("2026-12-18")

        class _Provider:
            source_name = "测试自动源"

            def __init__(self):
                self.calls = 0

            def fetch_categories(self):
                self.calls += 1
                return blocks

        provider = _Provider()
        now2 = datetime(2026, 12, 18, 18, 0, 0)
        svc = IndexValuationService(provider=provider, now_fn=lambda: now2)
        with mock.patch.dict(os.environ, {"JIAN_AUTO_DAILY": "1",
                                          "JIAN_AUTO_INDEX_VALUATION": "1"}):
            view = IndexValuationView(None, service=svc, auto_load=True)
            try:
                # 打开即用：先展示旧缓存（12-17），后台自动发起一次刷新
                self.assertEqual(view.chip_date.text(), "数据截至 2026-12-17")
                self.assertTrue(view.is_refreshing() or provider.calls == 1)
                self.assertTrue(self._wait(
                    lambda: provider.calls == 1 and not view.is_refreshing()
                    and view._worker is None))
                self.assertEqual(provider.calls, 1)
                self.assertEqual(view._snapshot["updated_at"], "2026-12-18")
                self.assertIn("来源 测试自动源 · 最新", view.chip_source.text())
                self.assertTrue(view.lbl_status.isHidden())
                self.assertIn("本地历史", view.chip_source.toolTip())
            finally:
                view.shutdown()
                view.close()
                view.deleteLater()

    def test_auto_refresh_failure_keeps_cache_and_uses_inline_status(self):
        class _FailProvider:
            source_name = "失败测试源"

            def __init__(self):
                self.calls = 0

            def fetch_categories(self):
                self.calls += 1
                raise RuntimeError("模拟接口不可用")

        provider = _FailProvider()
        now2 = datetime(2026, 12, 18, 18, 0, 0)
        svc = IndexValuationService(provider=provider, now_fn=lambda: now2)
        with mock.patch.dict(os.environ, {"JIAN_AUTO_DAILY": "1",
                                          "JIAN_AUTO_INDEX_VALUATION": "1"}):
            view = IndexValuationView(None, service=svc, auto_load=True)
            try:
                self.assertTrue(self._wait(
                    lambda: provider.calls == 1 and not view.is_refreshing()
                    and view._worker is None))
                self.assertEqual(provider.calls, 1)
                # 旧缓存保留，页面仍可正常浏览
                self.assertTrue(view._snapshot["ok"])
                self.assertEqual(len(view.model.data_rows()), 13)
                self.assertIn("更新失败·沿用缓存", view.chip_source.text())
                self.assertFalse(view.lbl_status.isHidden())
                self.assertIn("后台自动更新失败", view.lbl_status.text())
                self.assertIn("沿用本地缓存", view.lbl_status.text())
                self.assertIn("2026-12-17", view.lbl_status.text())
                self.assertIsNone(QApplication.activeModalWidget())
            finally:
                view.shutdown()
                view.close()
                view.deleteLater()


if __name__ == "__main__":
    unittest.main()
