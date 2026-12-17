"""指数详情页 · UI 冒烟（★2.46 / INDEX-VALUATION S2）。"""
from __future__ import annotations

import math
import os
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

import pandas as pd
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton

from config import settings
from core.index_valuation import BAND_LABELS
from core.index_valuation_detail import valuation_band_for_pct
from core.preferences import DEFAULTS, preferences
from data import index_registry
from data.index_valuation_detail import (
    BOND_10Y_NAME, ZONE_MACRO_ECO, IndexValuationDetailService,
    _atomic_write_json, normalize_constituents,
)
from data.index_valuation_history import (
    HISTORY_COLUMNS, ZONE_INDEX_VALUATION_HISTORY,
)
from data.index_valuation_service import IndexValuationService
from data.market_db import get_lake
from ui.theme import set_theme
from ui.views.index_detail import DETAIL_TABS, IndexDetailPage
from ui.views.index_valuation import IndexValuationView
from ui.widgets.styles import apply_ui_font

app = QApplication.instance() or QApplication([])
CODE = "000811.CSI"
NOW = datetime(2026, 12, 17, 18, 30, 0)


def _seed_detail():
    lake = get_lake()
    n = 1100
    dates = pd.bdate_range(end="2026-12-17", periods=n)
    ds = [d.strftime("%Y-%m-%d") for d in dates]
    pe = [10.0 + 2.5 * math.sin(i / 9.0) for i in range(n)]
    pb = [2.1 + 0.45 * math.sin(i / 11.0) + i * 0.0004 for i in range(n)]
    xilv = [2.0 + 0.35 * math.cos(i / 13.0) for i in range(n)]
    roe = [0.08 + 0.04 * math.sin(i / 15.0) for i in range(n)]
    close = [6000 + i * 1.5 + 180 * math.sin(i / 7.0) for i in range(n)]
    hist = pd.DataFrame({
        "date": ds, "pe": pe, "pb": pb, "xilv": xilv, "roe": roe,
        "close": close, "source": "参考站公开接口",
        "fetched_at": "2026-12-17 18:00:00",
    })[HISTORY_COLUMNS]
    assert lake.save_data(ZONE_INDEX_VALUATION_HISTORY, CODE, hist)
    y = pd.DataFrame({
        "date": ds,
        "yield_10y": [1.5 + 0.1 * math.sin(i / 20.0) for i in range(n)],
        "source": "akshare bond_zh_us_rate",
        "fetched_at": "2026-12-17 18:00:00",
    })
    assert lake.save_data(ZONE_MACRO_ECO, BOND_10Y_NAME, y)
    last = hist.iloc[-1]
    pct_pb = sum(1 for v in pb if v <= last["pb"] + 1e-12) / len(pb) * 100
    row = {
        "kind": "index", "code": CODE, "name": "细分有色", "recommand": "pb",
        "category_keys": ("hy",), "pe": float(last["pe"]), "pe_pct": 50.0,
        "pb": float(last["pb"]), "pb_pct": round(pct_pb, 2),
        "xilv": float(last["xilv"]), "xilv_pct": 60.0,
        "roe": float(last["roe"]), "ytd": -12.34, "insufficient": False,
        "start_date": "", "stale": False, "update_time": "2026-12-17",
        "not_applicable": False, "desc": "中性", "source": "参考站公开接口",
        "fetched_at": "2026-12-17 18:00:00",
    }
    raw = {
        "code": CODE, "has_data": True,
        "gp": {"list": [
            {"code": f"60010{i}.SH", "name": f"样本股{i}",
             "perect": str(20 - i * 1.5), "price": str(10 + i),
             "zdf": str((-1) ** i * 1.2),
             "sw_category": "有色金属" if i < 6 else "钢铁",
             "scale": f"{3000 - i * 100}亿"}
            for i in range(10)
        ]},
        "hy": {
            "sw_category": {"series": [
                {"name": "有色金属", "data": 82.5, "data1": "82.50%"},
                {"name": "钢铁", "data": 10.0, "data1": "10.00%"},
                {"name": "国防军工", "data": 4.5, "data1": "4.50%"},
                {"name": "基础化工", "data": 3.0, "data1": "3.00%"},
            ]},
            "zz_category": {"series": [
                {"name": "原材料", "data": 70.0, "data1": "70.00%"},
                {"name": "工业", "data": 30.0, "data1": "30.00%"},
            ]},
            "wind_category": {"series": [
                {"name": "材料", "data": 100.0, "data1": "100.00%"},
            ]},
        },
    }
    svc = IndexValuationDetailService(lake=lake)
    cdata = normalize_constituents(raw, code=CODE,
                                   fetched_at="2026-12-17 18:00:00")
    _atomic_write_json(svc._constituents_path(CODE), cdata)
    return row


def _fake_blocks(row_override: dict):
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
            "recommand": "pb" if code == CODE else "",
            "insufficient": code == "HSTECH.HI",
            "start_date": "2020-07-27" if code == "HSTECH.HI" else "",
            "stale": False, "update_time": "2026-12-17",
            "not_applicable": na, "desc": "估值不适用" if na else "中性",
        }
        if code == CODE:
            raw.update({k: row_override.get(k) for k in (
                "pe", "pe_pct", "pb", "pb_pct", "xilv", "xilv_pct", "roe", "ytd")})
        for key in reg["category_keys"]:
            if key in by_cat:
                by_cat[key].append(dict(raw))
    return [{"key": k, "rows": by_cat[k]} for k in index_registry.INDEX_CATEGORY_KEYS]


class _FakeProvider:
    source_name = "测试参考站"

    def __init__(self, blocks=None):
        self.blocks = blocks
        self.history_calls = []
        self.constituent_calls = 0

    def fetch_categories(self):
        return self.blocks

    def fetch_history(self, code, metric="pe", years=10):
        self.history_calls.append((code, metric, years))
        dates = pd.bdate_range(end="2026-12-17", periods=40)
        base = {"pe": 11.0, "pb": 2.4, "xilv": 2.3, "roe": 21.4}[metric]
        return [{"date": d.strftime("%Y-%m-%d"), "value": base * (1 + i * 0.01),
                 "close": 8000.0 + i * 10} for i, d in enumerate(dates)]

    def fetch_constituents(self, code):
        self.constituent_calls += 1
        return {
            "code": code, "has_data": True,
            "gp": {"list": [{"code": "601899.SH", "name": "紫金矿业",
                             "perect": "18.19", "price": "25.25", "zdf": "2.43",
                             "sw_category": "有色金属", "scale": "6715亿"}]},
            "hy": {"sw_category": {"series": [
                {"name": "有色金属", "data": 100.0, "data1": "100.00%"}]}},
        }


class _FailProvider(_FakeProvider):
    def fetch_history(self, code, metric="pe", years=10):
        raise RuntimeError("网络不可用")

    def fetch_constituents(self, code):
        raise RuntimeError("组件接口不可用")


class TestIndexDetailUI(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_path = preferences.path
        self._old_data = dict(preferences._data)
        self._old_env = {k: os.environ.get(k) for k in (
            "JIAN_AUTO_DAILY", "JIAN_AUTO_INDEX_VALUATION")}
        os.environ["JIAN_AUTO_DAILY"] = "0"
        os.environ["JIAN_AUTO_INDEX_VALUATION"] = "0"
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_idx_detail_ui_")
        settings.USER_DATA_DIR = self._tmp.name
        preferences.path = os.path.join(self._tmp.name, "preferences.json")
        preferences._data = dict(DEFAULTS)
        set_theme("light")
        self.row = _seed_detail()
        self.provider = _FakeProvider(_fake_blocks(self.row))
        self.svc = IndexValuationService(provider=self.provider,
                                         now_fn=lambda: datetime(2026, 12, 17, 18, 0, 0))
        self.svc.refresh(now=datetime(2026, 12, 17, 18, 0, 0))
        self.detail_svc = IndexValuationDetailService(
            lake=get_lake(), provider=self.provider, now_fn=lambda: NOW)
        self.view = IndexValuationView(None, service=self.svc,
                                       detail_service=self.detail_svc,
                                       auto_load=True)
        apply_ui_font(self.view)
        self.detail = self.view.detail

    def tearDown(self):
        try:
            self.view.shutdown()
        except Exception:  # noqa: BLE001
            pass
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

    def _open(self):
        self.view._on_row_clicked(self.row)
        app.processEvents()
        self.assertIs(self.view.stack.currentWidget(), self.detail)
        return self.detail

    def test_header_quote_and_defaults(self):
        detail = self._open()
        self.assertEqual(detail.hero.lbl_name.text(), "细分有色")
        self.assertEqual(detail.hero.lbl_code.text(), CODE)
        hero_data = detail.hero.data()
        self.assertEqual(hero_data["main_metric"], "pb")
        self.assertEqual(hero_data["pct_source"], "history")
        self.assertEqual(detail.hero.band(),
                         valuation_band_for_pct("pb", hero_data["pct"]))
        self.assertEqual(detail.hero.lbl_level.text(),
                         BAND_LABELS[hero_data["band"]])
        self.assertIn("PB", detail.hero.lbl_metrics.text())
        self.assertIn("PB（荐PB）", detail.hero.chip_metric.text())
        self.assertIn("参考站接口", detail.hero.chip_source.text())
        self.assertIn("2026-12-17", detail.hero.chip_date.text())
        self.assertIn("不预测未来收益", detail.hero.lbl_note.text())
        self.assertEqual(detail.tile_date.lbl_value.text(), "2026-12-17")
        self.assertTrue(detail.quote_chart.has_data())
        self.assertNotIn(detail.tile_close.lbl_value.text(), ("", "—"))
        pane = detail.valuation_pane
        self.assertEqual(detail.current_tab(), "valuation")
        self.assertEqual(pane.metric, "pb")
        self.assertEqual(pane.range_key, "10")
        self.assertEqual(pane.overlays(), {"close": False, "mean": False,
                                           "std": False, "ma70": False})
        self.assertEqual(pane.chart.overlays(), pane.overlays())
        self.assertTrue(pane.seg_rp.isHidden())
        self.assertFalse(pane.payload["empty"])
        self.assertIn("市净率(PB)", pane.lbl_snap.text())
        labels = pane.seg_metric.labels()
        self.assertIn("主指标", labels[1])
        self.assertIn("分位色带", [it.get("text") for it in pane.legend.items()])
        self.assertTrue(detail.lbl_status.isHidden())
        self.assertFalse(detail.body.grab().isNull())
        self.assertFalse(detail.quote_chart.grab().isNull())
        self.assertFalse(pane.chart.grab().isNull())

    def test_metric_rp_range_overlays_and_roe(self):
        detail = self._open()
        pane = detail.valuation_pane
        buttons = {b.property("segment_key"): b for b in pane.seg_metric.buttons()}
        buttons["rp"].click()
        app.processEvents()
        self.assertEqual(pane.metric, "rp")
        self.assertFalse(pane.seg_rp.isHidden())
        self.assertEqual(pane.payload["metric"], "rp")
        self.assertEqual(pane.payload["rp_mode"], "diff")
        rp_buttons = {b.property("segment_key"): b for b in pane.seg_rp.buttons()}
        rp_buttons["ratio"].click()
        app.processEvents()
        self.assertEqual(pane.rp_mode, "ratio")
        self.assertIn("比值", pane.payload["meta"]["label"])
        self.assertIn("比值 = 1/PE", pane.lbl_note.text())
        pane.chk_close.click()
        pane.chk_mean.click()
        pane.chk_std.click()
        pane.chk_ma70.click()
        app.processEvents()
        self.assertEqual(pane.chart.overlays(),
                         {"close": True, "mean": True, "std": True, "ma70": True})
        legend_texts = [it.get("text") for it in pane.legend.items()]
        self.assertIn("收盘价（右轴）", legend_texts)
        self.assertIn("区间均值", legend_texts)
        self.assertIn("±1σ", legend_texts)
        self.assertIn("70日均线", legend_texts)
        old_len = pane.payload["range_n"]
        range_buttons = {b.property("segment_key"): b for b in pane.seg_range.buttons()}
        range_buttons["3"].click()
        app.processEvents()
        self.assertEqual(pane.range_key, "3")
        self.assertLess(pane.payload["range_n"], old_len)
        self.assertGreater(pane.payload["range_n"], 0)
        detail.show_row(self.row)
        app.processEvents()
        self.assertEqual(pane.metric, "pb")
        self.assertEqual(pane.range_key, "10")
        self.assertEqual(pane.overlays(), {"close": False, "mean": False,
                                           "std": False, "ma70": False})
        self.assertFalse(pane.chk_close.isChecked())
        detail.show_tab("roe")
        app.processEvents()
        self.assertEqual(detail.current_tab(), "roe")
        roe = detail.roe_pane
        self.assertEqual(roe.overlays(), {"close": False, "mean": False,
                                          "std": False, "ma70": False})
        self.assertFalse(roe.payload["empty"])
        self.assertIn("ROE", roe.lbl_snap.text())
        self.assertNotIn("贵贱", roe.lbl_note.text())
        self.assertNotIn("不作为", roe.lbl_note.text())
        roe.chk_mean.click()
        app.processEvents()
        self.assertTrue(roe.chart.overlays()["mean"])
        self.assertIn("区间均值", [it.get("text") for it in roe.legend.items()])
        # 全屏/放大窗口：保留快照/图例/说明/叠加开关，窗口与图表可自适应缩放
        roe.btn_full.click()
        app.processEvents()
        dlg = roe._fullscreen_dlg
        self.assertIsNotNone(dlg)
        self.assertTrue(dlg.chart.is_expandable())
        self.assertIn("ROE", dlg.windowTitle())
        self.assertIn("ROE", dlg.lbl_snap.text())
        self.assertIn("区间", dlg.lbl_note.text())
        self.assertIn("极低", [it.get("text") for it in dlg.legend.items()])
        self.assertEqual(set(dlg.toggle_states()), {"mean", "ma70"})
        self.assertTrue(dlg.toggle_states()["mean"])
        self.assertTrue(bool(dlg.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint))
        w0, h0 = dlg.chart.width(), dlg.chart.height()
        dlg.resize(max(dlg.minimumWidth(), 1180), max(dlg.minimumHeight(), 760))
        app.processEvents()
        self.assertGreater(dlg.chart.width(), w0)
        self.assertGreater(dlg.chart.height(), h0)
        dlg._toggles["ma70"].click()
        app.processEvents()
        self.assertTrue(roe.ma70)
        self.assertTrue(roe.chk_ma70.isChecked())
        self.assertTrue(dlg.chart.overlays()["ma70"])
        self.assertIn("70日均线", [it.get("text") for it in dlg.legend.items()])
        roe._fullscreen_dlg.close()
        app.processEvents()
        pane.btn_full.click()
        app.processEvents()
        dlg2 = pane._fullscreen_dlg
        self.assertIsNotNone(dlg2)
        self.assertIn("估值走势", dlg2.windowTitle())
        self.assertIn("PB", dlg2.lbl_snap.text())
        self.assertIn("分位色带", [it.get("text") for it in dlg2.legend.items()])
        self.assertEqual(set(dlg2.toggle_states()), {"close", "mean", "std", "ma70"})
        self.assertTrue(bool(dlg2.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint))
        w1, h1 = dlg2.chart.width(), dlg2.chart.height()
        dlg2.resize(max(dlg2.minimumWidth(), 1300), max(dlg2.minimumHeight(), 820))
        app.processEvents()
        self.assertGreater(dlg2.chart.width(), w1)
        self.assertGreater(dlg2.chart.height(), h1)
        dlg2._toggles["close"].click()
        app.processEvents()
        self.assertTrue(pane.close_overlay)
        self.assertTrue(pane.chk_close.isChecked())
        self.assertTrue(dlg2.chart.overlays()["close"])
        self.assertIn("收盘价（右轴）", [it.get("text") for it in dlg2.legend.items()])
        dlg2.close()
        app.processEvents()

    def test_performance_info_stage_constituents(self):
        detail = self._open()
        tabs = self.detail.tab_buttons
        tabs["performance"].click()
        app.processEvents()
        perf = detail.performance_pane
        self.assertEqual(detail.current_tab(), "performance")
        self.assertEqual(perf.payload["range_key"], "ytd")
        self.assertEqual(perf.mode, "net")
        self.assertTrue(perf.payload["ok"])
        self.assertIn("%", perf.lbl_big.text())
        self.assertIn("最大回撤", perf.lbl_pill_dd.text())
        perf.seg_mode.set_current("dd", emit=True)
        perf.seg_range.set_current("1y", emit=True)
        app.processEvents()
        self.assertEqual(perf.mode, "dd")
        self.assertEqual(perf.payload["range_key"], "1y")
        tabs["info"].click()
        app.processEvents()
        info = detail.info_pane
        self.assertEqual(len(info.rows), 6)
        self.assertEqual(info.table.rowCount(), 6)
        self.assertEqual(info.rows[-1]["key"], "close")
        self.assertIsNone(info.rows[-1]["pct"])
        self.assertEqual(info.rows[4]["pct_style"], "neutral")
        tabs["stage"].click()
        app.processEvents()
        stage = detail.stage_pane
        self.assertEqual(stage.kind, "stage")
        self.assertEqual(stage.table.rowCount(), 6)
        self.assertFalse(stage.more_wrap.isHidden())
        self.assertIn("展开全部 12 条", stage.btn_more.text())
        stage.btn_more.click()
        app.processEvents()
        self.assertEqual(stage.table.rowCount(), 12)
        self.assertIn("收起", stage.btn_more.text())
        month_btn = {b.property("segment_key"): b for b in stage.seg.buttons()}["month"]
        month_btn.click()
        app.processEvents()
        self.assertEqual(stage.kind, "month")
        self.assertFalse(stage.expanded)
        self.assertEqual(stage.table.rowCount(), 6)
        tabs["constituents"].click()
        app.processEvents()
        cons = detail.constituents_pane
        self.assertEqual(cons.seg_ind.count(), 3)
        self.assertEqual(cons.seg_ind.labels(), ["申万行业", "中证行业", "Wind行业"])
        self.assertEqual(cons.current_industry_system(), "sw")
        self.assertEqual(len(cons.donut.items()), 4)
        self.assertEqual(len(cons.legend_rows()), 4)
        # 切换多行业体系：中证 / Wind 各自数据显示（来源参考站 hy.zz_category / wind_category）
        cons.seg_ind.set_current("zz", emit=True)
        app.processEvents()
        self.assertEqual(cons.current_industry_system(), "zz")
        self.assertEqual(len(cons.donut.items()), 2)
        self.assertEqual(cons.legend_rows()[0]["name"], "原材料")
        cons.seg_ind.set_current("wind", emit=True)
        app.processEvents()
        self.assertEqual(len(cons.donut.items()), 1)
        self.assertEqual(cons.legend_rows()[0]["name"], "材料")
        cons.seg_ind.set_current("sw", emit=True)
        app.processEvents()
        self.assertEqual(len(cons.donut.items()), 4)
        self.assertEqual(cons.table.rowCount(), 10)
        self.assertIn("共 10 只", cons.lbl_count.text())
        self.assertIn("2026-12-17", cons.lbl_asof.text())
        fund_texts = [w.text() for w in cons.funds_card.findChildren(QLabel)]
        self.assertTrue(any("关联基金" in x for x in fund_texts))
        self.assertEqual(cons.funds_card.current_tab(), "hot")
        self.assertTrue(any("动态数据" in x for x in fund_texts))
        self.assertTrue(any("场外基金" in x for x in fund_texts))
        all_btn_texts = " ".join(b.text() for b in detail.findChildren(QPushButton))
        self.assertNotIn("盈利预测", all_btn_texts)
        self.assertNotIn("相关性分析", [k for k, _ in DETAIL_TABS])

    def test_constituent_double_click_watch_and_kline(self):
        from data.watchlist_store import WatchlistStore
        from ui.dialogs.security_actions import SecurityActionDialog

        detail = self._open()
        detail.show_tab("constituents")
        app.processEvents()
        cons = detail.constituents_pane
        first = cons.table.data()[0]
        code = str(first.get("code") or "")
        self.assertTrue(code)

        # 对话框本身：两种选择 + 已在自选禁用
        dlg = SecurityActionDialog(None, "样本股", "600100", in_watchlist=False)
        dlg.btn_kline.click()
        self.assertEqual(dlg.choice, "kline")
        dlg2 = SecurityActionDialog(None, "样本股", "600100", in_watchlist=True)
        self.assertFalse(dlg2.btn_watch.isEnabled())
        self.assertEqual(dlg2.btn_watch.text(), "已在自选")
        dlg2.close()

        # 双击 → 加入自选（成分代码 600100.SH 规范成 6 位代码入库）
        six_code = str(code).split(".")[0]
        with mock.patch("ui.views.index_detail.ask_security_action",
                        return_value="watch") as ask:
            cons.table.cellDoubleClicked.emit(0, 0)
            app.processEvents()
        self.assertEqual(ask.call_args[0][1:3], (first["name"], six_code))
        wl = WatchlistStore()
        self.assertTrue(wl.contains(six_code))
        self.assertIn("已加入自选", detail.lbl_status.text())

        # 双击 → 查看 K 线（走主窗口行情页）
        class _Market:
            def __init__(self):
                self.loaded = []

            def load_symbol(self, symbol, name=""):
                self.loaded.append((symbol, name))
                return True

        class _Win:
            def __init__(self):
                self.page_market = _Market()
                self.switched = []

            def switch_to(self, key):
                self.switched.append(key)

            def page_if_built(self, key):
                return None

        win = _Win()
        self.view.main_win = win
        with mock.patch("ui.views.index_detail.ask_security_action",
                        return_value="kline"):
            cons.table.cellDoubleClicked.emit(1, 0)
            app.processEvents()
        # 第一行（600100）已在自选，第二次双击第二行（601001）走K线
        second = cons.table.data()[1]
        self.assertEqual(win.page_market.loaded,
                         [(str(second["code"]).split(".")[0], second["name"])])
        self.assertEqual(win.switched, ["market"])

    def test_associated_funds_tabs_and_double_click(self):
        from data.index_valuation_detail import _atomic_write_json, normalize_funds
        from data.watchlist_store import WatchlistStore

        detail = self._open()
        raw = {
            "sum": 3,
            "hot": {"list": [
                {"fund_code": "516650", "fund_name": "华夏细分有色ETF",
                 "gm": "87.61亿", "main_code": "516650", "zf": -0.49},
            ]},
            "all": {"list": [
                {"fund_code": "516650", "fund_name": "华夏细分有色ETF",
                 "gm": "87.61亿", "main_code": "516650", "zf": -0.49},
                {"fund_code": "016707", "fund_name": "华夏联接A",
                 "gm": "11.58亿", "main_code": "016707", "zf": -0.45},
            ]},
            "etf": {"list": [
                {"fund_code": "516650", "fund_name": "华夏细分有色ETF",
                 "gm": "87.61亿", "main_code": "516650", "zf": -0.49},
            ]},
            "cw_fund": {"list": [
                {"fund_code": "016707", "fund_name": "华夏联接A",
                 "gm": "11.58亿", "main_code": "016707", "zf": -0.45},
            ]},
        }
        payload = normalize_funds(raw, code=CODE, fetched_at="2026-12-17 18:00:00")
        _atomic_write_json(detail._service._funds_path(CODE), payload)
        detail._reload_cache()
        detail._render_all()
        detail.show_tab("constituents")
        app.processEvents()
        card = detail.constituents_pane.funds_card
        self.assertEqual(card.current_tab(), "hot")
        self.assertEqual(card.table.rowCount(), 1)
        self.assertIn("共 3 只", card.lbl_count.text())
        self.assertTrue(card.table.data()[0]["exchange"])
        self.assertEqual(card.table.data()[0]["fund_code"], "516650")

        # 双击场内 ETF → 加入自选
        with mock.patch("ui.views.index_detail.ask_security_action",
                        return_value="watch") as ask:
            card.table.cellDoubleClicked.emit(0, 0)
            app.processEvents()
        self.assertEqual(ask.call_args.kwargs.get("kind"), "fund")
        self.assertTrue(WatchlistStore().contains("516650"))
        self.assertIn("已加入自选", detail.lbl_status.text())

        # 双击场内 ETF → 查看 K 线（主窗口行情页）
        class _Market:
            def __init__(self):
                self.loaded = []

            def load_symbol(self, symbol, name=""):
                self.loaded.append((symbol, name))
                return True

        class _Win:
            def __init__(self):
                self.page_market = _Market()
                self.switched = []

            def switch_to(self, key):
                self.switched.append(key)

            def page_if_built(self, key):
                return None

        win = _Win()
        self.view.main_win = win
        buttons = {b.property("segment_key"): b for b in card.seg.buttons()}
        buttons["etf"].click()
        app.processEvents()
        with mock.patch("ui.views.index_detail.ask_security_action",
                        return_value="kline"):
            card.table.cellDoubleClicked.emit(0, 0)
            app.processEvents()
        self.assertEqual(win.page_market.loaded,
                         [("516650", "华夏细分有色ETF")])
        self.assertEqual(win.switched, ["market"])

        # 场外基金：双击不弹确认窗、不加自选、不跳转
        buttons["cw_fund"].click()
        app.processEvents()
        self.assertEqual(card.current_tab(), "cw_fund")
        self.assertFalse(card.table.data()[0]["exchange"])
        with mock.patch("ui.views.index_detail.ask_security_action") as ask2:
            card.table.cellDoubleClicked.emit(0, 0)
            app.processEvents()
        ask2.assert_not_called()

    def test_export_png_and_theme(self):
        detail = self._open()
        out = os.path.join(self._tmp.name, "out.png")
        with mock.patch("ui.views.index_detail.QFileDialog.getSaveFileName",
                        return_value=(out, "PNG 图片 (*.png)")) as m:
            path = detail.export_png()
        self.assertEqual(path, out)
        self.assertTrue(os.path.exists(out))
        with open(out, "rb") as fh:
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
        self.assertGreater(os.path.getsize(out), 1000)
        args = m.call_args[0]
        self.assertIn("PNG", args[3])
        self.assertNotIn("CSV", args[3].upper())
        self.assertIn("细分有色_000811.CSI_2026-12-17.png", args[2])
        self.assertIn("已导出图片", detail.lbl_status.text())
        with mock.patch("ui.views.index_detail.QFileDialog.getSaveFileName",
                        return_value=("", "")):
            self.assertEqual(detail.export_png(), "")
        detail.show_tab("info")
        app.processEvents()
        out2 = os.path.join(self._tmp.name, "out2")
        with mock.patch("ui.views.index_detail.QFileDialog.getSaveFileName",
                        return_value=(out2, "PNG 图片 (*.png)")):
            path2 = detail.export_png()
        self.assertEqual(path2, out2 + ".png")
        self.assertTrue(os.path.exists(out2 + ".png"))
        set_theme("dark")
        detail.apply_theme()
        app.processEvents()
        self.assertFalse(detail.body.grab().isNull())
        set_theme("light")
        detail.apply_theme()
        app.processEvents()
        self.assertEqual(detail.hero.lbl_name.text(), "细分有色")

    def test_list_navigation_back_and_non_index_placeholder(self):
        self.view._on_category_clicked("hy")
        self.view.search.setText("细分")
        app.processEvents()
        model = self.view.table.model()
        rows = model.data_rows()
        self.assertGreaterEqual(len(rows), 1)
        idx = next(i for i, r in enumerate(rows) if r["code"] == CODE)
        self.view.table._on_clicked(model.index(idx, 0))
        app.processEvents()
        self.assertIs(self.view.stack.currentWidget(), self.detail)
        self.assertEqual(self.detail.hero.lbl_code.text(), CODE)
        self.detail.btn_back.click()
        app.processEvents()
        self.assertIs(self.view.stack.currentWidget(), self.view._list_page)
        self.assertEqual(self.view._category, "hy")
        self.assertEqual(self.view.search.text(), "细分")
        self.assertLess(len(model.data_rows()), 94)
        self.view._on_row_clicked({"kind": "watch", "code": "510300",
                                   "name": "沪深300ETF"})
        app.processEvents()
        self.assertIs(self.view.stack.currentWidget(), self.view.placeholder)
        self.assertIn("沪深300ETF", self.view.placeholder.lbl_title.text())
        self.view.placeholder.btn_back.click()
        app.processEvents()
        self.assertIs(self.view.stack.currentWidget(), self.view._list_page)

    def test_background_fetch_success_and_failure(self):
        code = "000300.SH"
        row = dict(self.row, code=code, name="沪深300", recommand="",
                   pb_pct=50.0, pe_pct=50.0, xilv_pct=50.0)
        provider = _FakeProvider(_fake_blocks(self.row))

        def fake_bond():
            return pd.DataFrame({
                "date": ["2026-12-16", "2026-12-17"],
                "yield_10y": [1.50, 1.49], "source": "测试国债",
                "fetched_at": "2026-12-17 18:00:00"})

        svc = IndexValuationDetailService(lake=get_lake(), provider=provider,
                                          bond_fetcher=fake_bond, now_fn=lambda: NOW)
        page = IndexDetailPage(None, service=svc, auto_fetch=False)
        try:
            page.show_row(row)
            app.processEvents()
            self.assertFalse(page.is_fetching())
            self.assertEqual(len(provider.history_calls), 0)
            self.assertTrue(svc.needs_refresh(code)["history"])
            self.assertTrue(page.start_fetch(force=True))
            self.assertTrue(self._wait(
                lambda: not page.is_fetching() and page._worker is None))
            res = page._last_fetch_result
            self.assertTrue(res["history_ok"])
            self.assertTrue(res["bond_fetched"])
            self.assertTrue(res["constituents_fetched"])
            self.assertEqual(res["errors"], [])
            self.assertTrue(get_lake().exists(ZONE_INDEX_VALUATION_HISTORY, code))
            self.assertIn("已补全详情数据", page.lbl_status.text())
            self.assertFalse(page.valuation_pane.payload["empty"])
            self.assertTrue(os.path.exists(svc._constituents_path(code)))
        finally:
            page.shutdown()
            page.close()
            page.deleteLater()
        code2 = "000905.SH"
        row2 = dict(row, code=code2, name="中证500")
        fail_svc = IndexValuationDetailService(
            lake=get_lake(), provider=_FailProvider(None),
            bond_fetcher=lambda: (_ for _ in ()).throw(RuntimeError("bond down")),
            now_fn=lambda: NOW)
        page2 = IndexDetailPage(None, service=fail_svc, auto_fetch=False)
        try:
            page2.show_row(row2)
            self.assertTrue(page2.start_fetch(force=True))
            self.assertTrue(self._wait(
                lambda: not page2.is_fetching() and page2._worker is None))
            res2 = page2._last_fetch_result
            self.assertTrue(res2["errors"])
            self.assertIn("当前展示本地缓存", page2.lbl_status.text())
            self.assertIsNone(QApplication.activeModalWidget())
        finally:
            page2.shutdown()
            page2.close()
            page2.deleteLater()
        # 自动补全：auto_fetch=True 时打开详情即后台抓缺失数据（不阻塞）
        code3 = "000852.SH"
        row3 = dict(row, code=code3, name="中证1000")
        provider3 = _FakeProvider(_fake_blocks(self.row))

        def fake_bond3():
            return pd.DataFrame({
                "date": ["2026-12-17"], "yield_10y": [1.49],
                "source": "测试国债", "fetched_at": "2026-12-17 18:00:00"})

        svc3 = IndexValuationDetailService(lake=get_lake(), provider=provider3,
                                           bond_fetcher=fake_bond3, now_fn=lambda: NOW)
        page3 = IndexDetailPage(None, service=svc3, auto_fetch=True)
        try:
            page3.show_row(row3)
            self.assertTrue(page3.is_fetching() or page3._worker is not None)
            self.assertTrue(self._wait(
                lambda: not page3.is_fetching() and page3._worker is None))
            self.assertEqual(len(provider3.history_calls), 4)
            self.assertIn("已补全详情数据", page3.lbl_status.text())
        finally:
            page3.shutdown()
            page3.close()
            page3.deleteLater()


if __name__ == "__main__":
    unittest.main()
