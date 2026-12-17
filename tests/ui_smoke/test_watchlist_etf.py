"""自选股（Watchlist）ETF 适配测试（★2.43）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from PyQt6.QtWidgets import QApplication

from data.watchlist_store import WatchlistStore
from ui.widgets.desk_data import DeskData
from ui.widgets.desk_watch import DeskWatch


def _app():
    return QApplication.instance() or QApplication([])


class _Engine:
    def __init__(self):
        self.fund_queries = []

    def search_symbol(self, keyword):
        return pd.DataFrame()

    def search_fund_symbol(self, keyword):
        self.fund_queries.append(str(keyword))
        if str(keyword).strip() in ("510300", "沪深300ETF"):
            return pd.DataFrame([{"symbol": "510300", "name": "沪深300ETF"}])
        return pd.DataFrame()

    def resolve_symbol(self, code):
        if str(code) == "510500":
            return {"symbol": "510500", "name": "中证500ETF", "asset_type": "fund"}
        return None

    def list_stock_symbols(self):
        return ["600000"]

    def list_fund_symbols(self):
        return ["510300", "510500"]

    def list_futures_symbols(self):
        return []


class _Lake:
    def __init__(self, frames=None):
        self.frames = frames or {}
        self.calls = []

    def daily_zone_for(self, symbol):
        from data.asset_codes import is_fund_code
        return "etf_daily" if is_fund_code(symbol) else "kline_daily"

    def load_daily(self, symbol):
        self.calls.append(("load_daily", symbol))
        return self.frames.get(("load_daily", symbol), pd.DataFrame())

    def exists(self, zone, symbol):
        self.calls.append(("exists", zone, symbol))
        return (zone, symbol) in self.frames

    def load_data(self, zone, symbol):
        self.calls.append(("load_data", zone, symbol))
        return self.frames.get((zone, symbol), pd.DataFrame())


class TestWatchlistStoreEtf(unittest.TestCase):
    def test_store_accepts_etf_symbol_name_and_group(self):
        with tempfile.TemporaryDirectory(prefix="jian_wl_etf_") as tmp:
            path = str(Path(tmp) / "watchlist.json")
            store = WatchlistStore(path)
            self.assertTrue(store.add("510300", "沪深300ETF", group="核心"))
            self.assertTrue(store.contains("510300"))
            self.assertEqual(store.display_name("510300"), "沪深300ETF")
            self.assertEqual(store.group_of("510300"), "核心")
            reopened = WatchlistStore(path)
            self.assertEqual(reopened.symbols(), ["510300"])
            self.assertEqual(reopened.display_name("510300"), "沪深300ETF")


class TestDeskWatchEtf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def _page(self, lake=None):
        engine = _Engine()
        return SimpleNamespace(
            main_win=SimpleNamespace(engine=engine),
            data_lake=lake or _Lake(),
            current_symbol="510300", current_name="沪深300ETF",
            txt_watch_quick=SimpleNamespace(text=lambda: ""),
            cmb_watch_group=SimpleNamespace(currentData=lambda: "我的自选"),
            watchlist=WatchlistStore(tempfile.mktemp(prefix="jian_wl_", suffix=".json")),
            watch_group=None, watch_change=None,
            _refresh_watchlist=lambda: None,
        )

    def test_resolve_keyword_finds_fund_by_name_and_code(self):
        page = self._page()
        watch = DeskWatch(page)
        self.assertEqual(watch._resolve_keyword("沪深300ETF"), ("510300", "沪深300ETF"))
        self.assertIn("沪深300ETF", page.main_win.engine.fund_queries)
        # 直通 6 位 ETF 代码：resolve_symbol 补名称
        self.assertEqual(watch._resolve_keyword("510500"), ("510500", "中证500ETF"))
        # 股票名册仍优先；未知词返回空
        self.assertEqual(watch._resolve_keyword("查无此票"), ("", ""))

    def test_change_loader_reads_etf_daily_for_fund(self):
        frame = pd.DataFrame({
            "date": pd.to_datetime(["2026-12-16", "2026-12-17"]),
            "close": [4.0, 4.1],
        })
        lake = _Lake({("etf_daily", "510300"): frame})
        page = self._page(lake=lake)
        watch = DeskWatch(page)
        got = watch._load_daily_for_change("510300")
        self.assertEqual(len(got), 2)
        self.assertIn(("load_data", "etf_daily", "510300"), lake.calls)

    def test_change_loader_prefers_unified_load_daily(self):
        frame = pd.DataFrame({"date": pd.to_datetime(["2026-12-17"]), "close": [4.1]})
        lake = _Lake({("load_daily", "510300"): frame})
        page = self._page(lake=lake)
        watch = DeskWatch(page)
        self.assertEqual(len(watch._load_daily_for_change("510300")), 1)
        self.assertEqual(lake.calls[0], ("load_daily", "510300"))

    def test_desk_search_falls_back_to_fund_roster(self):
        page = self._page()
        page.txt_search = SimpleNamespace(text=lambda: "沪深300ETF")
        page.loaded = []
        page.load_symbol = lambda sym, name="": page.loaded.append((sym, name)) or True
        data = DeskData(page)
        data.search_and_load()
        self.assertEqual(page.loaded, [("510300", "沪深300ETF")])
        self.assertIn("沪深300ETF", page.main_win.engine.fund_queries)


if __name__ == "__main__":
    unittest.main()
