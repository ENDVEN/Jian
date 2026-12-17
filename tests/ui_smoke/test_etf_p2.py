"""ETF-LOF P2 冒烟（★2.42）：回测/参数研究统一读口 + 基准映射接线。"""
from __future__ import annotations

import unittest

import pandas as pd
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QApplication

from data.etf_benchmarks import tracking_index_for
from data.portfolio_store import DEFAULT_BASE
from ui.dialogs.portfolio_edit import PortfolioEditDialog
from ui.widgets.backtest_flow import BacktestFlow
from ui.widgets.symbol_pick import pick_symbol


def _app():
    return QApplication.instance() or QApplication([])


class _NameField:
    def __init__(self):
        self._text = ""

    def text(self):
        return self._text

    def setText(self, text):  # noqa: N802
        self._text = str(text)


class _FakeEngine:
    def search_symbol(self, keyword):
        return pd.DataFrame()

    def search_fund_symbol(self, keyword):
        if str(keyword).strip() in ("510300", "sh510300", "510500"):
            code = str(keyword).strip()[-6:]
            return pd.DataFrame([{"symbol": code, "name": "测试ETF"}])
        return pd.DataFrame()

    def resolve_symbol(self, symbol):
        if symbol == "510300":
            return {"symbol": "510300", "name": "沪深300ETF", "asset_type": "etf"}
        return None

    def list_stock_symbols(self):
        return ["600000"]

    def list_fund_symbols(self):
        return ["510300"]

    def list_futures_symbols(self):
        return []


class _FakeLake:
    def daily_zone_for(self, symbol):
        from data.asset_codes import is_fund_code
        return "etf_daily" if is_fund_code(symbol) else "kline_daily"

    def exists(self, zone, symbol):
        return False


class _FakePage:
    def __init__(self):
        self.main_win = type("W", (), {"engine": _FakeEngine()})()
        self.data_lake = _FakeLake()
        self.txt_symbol = _NameField()
        self.lbl_symbol = _NameField()
        self.cmb_index = type("C", (), {
            "text": "",
            "setCurrentText": lambda self, t: setattr(self, "text", t),
        })()
        self._refreshed = 0
        self._summarized = 0

    def _refresh_index_status(self):
        self._refreshed += 1

    def _refresh_summary(self):
        self._summarized += 1

    def _render_compare(self):
        pass


class TestBulkDownloadEtfPaste(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def test_paste_all_funds_routes_to_etf_zone_and_disables_adjust(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from data.sync_service import ZONE_ETF, ZONE_KLINE
        from ui.dialogs.bulk_download import BulkDownloadDialog
        hub = SimpleNamespace(job_progress=MagicMock(), job_failed=MagicMock(),
                              job_finished=MagicMock())
        dlg = BulkDownloadDialog(SimpleNamespace(downloads=hub))
        try:
            dlg._radios["paste"].setChecked(True)
            dlg.txt_paste.setPlainText("510300 159915 530000")
            self.assertEqual(dlg._collect_symbols(), ["159915", "510300", "530000"])
            self.assertEqual(dlg._zones_to_download(), [ZONE_ETF])
            self.assertFalse(dlg.cmb_adjust.isEnabled())
            self.assertIn("前复权", dlg.lbl_adjust_note.text())
            # 混合粘贴仍按股票任务提交（由 refresh_one 逐只自动分流基金到 etf_daily）
            dlg.txt_paste.setPlainText("600000 510300")
            self.assertEqual(dlg._zones_to_download(), [ZONE_KLINE])
            self.assertTrue(dlg.cmb_adjust.isEnabled())
        finally:
            dlg.deleteLater()


class TestEtfBacktestP2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def test_pick_symbol_resolves_etf_and_shows_cached_zone_agnostic(self):
        page = _FakePage()
        picked = pick_symbol(page, "510300", lake=page.data_lake)
        self.assertIsNotNone(picked)
        symbol, name, hint = picked
        self.assertEqual(symbol, "510300")
        self.assertEqual(name, "沪深300ETF")
        self.assertIn("510300", hint)

    def test_backtest_select_etf_autofills_tracking_index(self):
        page = _FakePage()
        page.txt_symbol.setText("510300")
        flow = BacktestFlow(page)
        flow.select_symbol()
        self.assertEqual(page.current_symbol, "510300")
        # 选 510300（沪深300ETF）⇒ 指数门控默认带入跟踪指数 sh000300
        self.assertIn("sh000300", page.cmb_index.text)
        self.assertIn("跟踪指数", page.lbl_symbol.text())
        self.assertGreaterEqual(page._refreshed, 1)
        self.assertGreaterEqual(page._summarized, 1)

    def test_backtest_prepare_uses_load_daily_for_etf(self):
        page = _FakePage()
        page.current_symbol = "510300"
        page.date_end = type("D", (), {"date": lambda self: QDate(2024, 1, 5)})()
        df = pd.DataFrame({
            "date": pd.to_datetime(["2024-01-04", "2024-01-05"]),
            "open": [4.0, 4.1], "high": [4.1, 4.2], "low": [3.9, 4.0],
            "close": [4.0, 4.1], "volume": [1000.0, 2000.0],
            "amount": [4000.0, 8200.0],
        })
        calls = {"load_daily": [], "load_data": [], "sync": [], "ready": []}

        class _L:
            def daily_zone_for(self, symbol):
                return "etf_daily"

            def load_daily(self, symbol):
                calls["load_daily"].append(symbol)
                return df

            def load_data(self, zone, symbol):
                calls["load_data"].append((zone, symbol))
                return pd.DataFrame()

        page.data_lake = _L()
        flow = BacktestFlow(page)
        flow._on_data_ready = lambda got: calls["ready"].append(got)
        flow._set_busy = lambda *a, **k: None
        flow._prepare_stock_then_run()
        self.assertEqual(calls["load_daily"], ["510300"])
        self.assertEqual(calls["load_data"], [])
        self.assertEqual(len(calls["ready"]), 1)

    def test_prepare_missing_etf_syncs_etf_zone(self):
        page = _FakePage()
        page.current_symbol = "510300"
        page.date_end = type("D", (), {"date": lambda self: QDate(2024, 1, 5)})()
        calls = {"sync": [], "hold": [], "ready": []}

        class _L:
            def daily_zone_for(self, symbol):
                return "etf_daily"

            def load_daily(self, symbol):
                return pd.DataFrame()

        page.data_lake = _L()

        class _Gate:
            def blocked_by(self, symbol, zone):
                return False

            def hold(self, symbol, zone):
                calls["hold"].append((symbol, zone))

        class _Worker:
            def __init__(self, symbol, zone=None, parent=None):
                calls["sync"].append((symbol, zone))
                self.finished = type("S", (), {"connect": lambda self, fn: None})()

            def start(self):
                pass

        import ui.widgets.backtest_flow as bf
        flow = BacktestFlow(page)
        flow._stock_gate = _Gate()
        flow._set_busy = lambda *a, **k: None
        orig_worker = bf.SingleSyncWorker
        bf.SingleSyncWorker = _Worker
        try:
            flow._prepare_stock_then_run()
        finally:
            bf.SingleSyncWorker = orig_worker
        self.assertEqual(calls["sync"], [("510300", "etf_daily")])
        self.assertEqual(calls["hold"], [("510300", "etf_daily")])
        self.assertEqual(calls["ready"], [])

    def test_portfolio_edit_suggests_etf_tracking_index(self):
        pf = {"name": "ETF组合", "members": [
            {"symbol": "510500", "name": "南方中证500ETF", "weight": 100.0}],
            "cash": 0.0, "base": dict(DEFAULT_BASE), "weight_mode": "equal",
            "rebalance": "monthly"}
        dlg = PortfolioEditDialog(pf)
        try:
            dlg._apply_etf_benchmark_suggestion(force=False)
            self.assertEqual(dlg.in_base_code.text(), "000905")
            self.assertEqual(dlg.in_base_name.text(), "中证500")
            # 多只 ETF 跟踪不同指数 ⇒ 不猜
            dlg.in_base_code.setText("000300")
            dlg.in_base_name.setText("沪深300")
            dlg._members = [{"symbol": "510300", "weight": 50.0},
                            {"symbol": "510500", "weight": 50.0}]
            dlg._apply_etf_benchmark_suggestion(force=True)
            self.assertEqual(dlg.in_base_code.text(), "000300")
            # 用户自定义基准（force=False）不被覆盖
            dlg.in_base_code.setText("000001")
            dlg.in_base_name.setText("上证指数")
            dlg._members = [{"symbol": "510500", "weight": 100.0}]
            dlg._apply_etf_benchmark_suggestion(force=False)
            self.assertEqual(dlg.in_base_code.text(), "000001")
            # 结果字典把常见跟踪指数归类为 index
            dlg.in_base_code.setText("000905")
            dlg.in_base_name.setText("中证500")
            out = dlg.result_portfolio()
            self.assertEqual(out["base"], {"kind": "index", "code": "000905", "name": "中证500"})
        finally:
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
