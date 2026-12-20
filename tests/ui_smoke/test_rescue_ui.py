"""救市监测页 UI 冒烟：页签顺序、Hero/主图/区段表/注记、动态池联动、主题与刷新 Worker。"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from unittest import mock

import pandas as pd
from PyQt6.QtWidgets import QApplication, QDialog

from config import settings
from core.preferences import DEFAULTS, preferences
from data.etf_flow_store import load_pool, save_pool
from data.index_valuation_history import (HISTORY_COLUMNS,
                                          ZONE_INDEX_VALUATION_HISTORY)
from data.market_db import get_lake
from data.rescue_monitor_service import invalidate_rescue_cache
from data.rescue_notes_store import add_note, notes_path
from ui.theme import set_theme, theme_tokens
from ui.widgets.etf_flow_parts import qss_color
from ui.widgets.etf_rescue_parts import RescueNoteDialog
from ui.views.etf_flow import EtfFlowView
import ui.workers_etf_flow as worker_mod
from ui.workers_etf_flow import RescueRefreshWorker

app = QApplication.instance() or QApplication([])


def _wait_until(pred, timeout: float = 8.0) -> bool:
    """等待后台 Worker 结果回主线程（处理事件循环，带超时）。"""
    end = time.perf_counter() + timeout
    while not pred():
        app.processEvents()
        if time.perf_counter() >= end:
            break
        time.sleep(0.005)
    app.processEvents()
    return bool(pred())


def _seed_rescue_data() -> tuple[str, str]:
    lake = get_lake()
    dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-08-03", periods=65)]
    ratios = [265.0] * len(dates)
    ratios[24], ratios[25] = 238.0, 236.0
    ratios[-1] = 254.36
    ep_start, ep_end = dates[24], dates[25]
    mdf = pd.DataFrame({
        "date": dates,
        "avg_guarantee_ratio": ratios,
        "fin_balance": [22000.0 + i for i in range(len(dates))],
    })
    assert lake.save_data("margin_daily", "A_SHARE", mdf)
    for code, name, index, step, a_before, a_after in (
        ("510300", "沪深300ETF", "沪深300", 1.0, 10.0, 10.0),
        ("159915", "创业板ETF", "创业板指", 2.0, 10.0, 50.0),
    ):
        n = len(dates)
        sh = pd.DataFrame({"date": dates,
                           "shares": [100e8 + i * step * 1e8 for i in range(n)],
                           "nav": [1.0] * n})
        assert lake.save_data("etf_share_daily", code, sh)
        amt = [a_before if d <= ep_end else a_after for d in dates]
        dl = pd.DataFrame({"date": dates, "close": [1.0] * n,
                           "amount": [a * 1e8 for a in amt],
                           "volume": [1e8] * n})
        assert lake.save_data("etf_daily", code, dl)
    bench = pd.DataFrame({
        "date": dates,
        "pe": [16.0] * len(dates), "pb": [1.5] * len(dates),
        "xilv": [2.0] * len(dates), "roe": [0.09] * len(dates),
        "close": [4800.0 + i * 5.0 for i in range(len(dates))],
        "source": ["test"] * len(dates),
        "fetched_at": ["2026-12-15 20:00:00"] * len(dates),
    })[list(HISTORY_COLUMNS)]
    assert lake.save_data(ZONE_INDEX_VALUATION_HISTORY, "000985.CSI", bench)
    save_pool([
        {"symbol": "510300", "name": "沪深300ETF", "index": "沪深300",
         "group": "core", "enabled": True},
        {"symbol": "159915", "name": "创业板ETF", "index": "创业板指",
         "group": "core", "enabled": True},
    ])
    return ep_start, ep_end


class RescueUITest(unittest.TestCase):
    def setUp(self):
        self._old_dir = settings.USER_DATA_DIR
        self._old_path = preferences.path
        self._old_data = dict(preferences._data)
        self._old_env = os.environ.get("JIAN_RESCUE_AUTO_REFRESH")
        os.environ["JIAN_RESCUE_AUTO_REFRESH"] = "0"
        self._tmp = tempfile.TemporaryDirectory(prefix="jian_rescue_ui_")
        settings.USER_DATA_DIR = self._tmp.name
        preferences.path = os.path.join(self._tmp.name, "preferences.json")
        preferences._data = dict(DEFAULTS)
        invalidate_rescue_cache()
        self.ep_start, self.ep_end = _seed_rescue_data()

    def tearDown(self):
        set_theme("light")
        invalidate_rescue_cache()
        settings.USER_DATA_DIR = self._old_dir
        preferences.path = self._old_path
        preferences._data = self._old_data
        if self._old_env is None:
            os.environ.pop("JIAN_RESCUE_AUTO_REFRESH", None)
        else:
            os.environ["JIAN_RESCUE_AUTO_REFRESH"] = self._old_env
        self._tmp.cleanup()

    def _open_rescue(self) -> EtfFlowView:
        view = EtfFlowView(None)
        view.resize(1360, 1100)
        view._goto_tab("rescue")
        self.assertTrue(_wait_until(
            lambda: view._rescue_loaded and not view._rescue_loading))
        app.processEvents()
        return view

    def test_tab_order_and_page_render(self):
        view = self._open_rescue()
        try:
            titles = [view.tabs.tabText(i) for i in range(view.tabs.count())]
            self.assertEqual(titles, ["概览", "救市监测", "资金走势", "成本跟踪",
                                      "资金结构", "成分明细", "数据来源"])
            self.assertEqual(view._tab_index["rescue"], 1)
            self.assertTrue(view._rescue_loaded)
            d = view._rescue_data
            self.assertTrue(d.get("ok"), d)
            self.assertEqual(d["pool"]["count"], 2)
            self.assertEqual(len(d["table_episodes"]), 1)
            self.assertTrue(view.btn_pool.isHidden())
            view._goto_tab("overview")
            app.processEvents()
            self.assertFalse(view.btn_pool.isHidden())
            view._goto_tab("rescue")
            app.processEvents()
            self.assertTrue(view.btn_pool.isHidden())

            # Hero：比例/状态/语义色统计（观察区→琥珀；历史分位低→红/橙）
            self.assertEqual(view.rescue_hero.lbl_ratio.text(), "254.36")
            self.assertEqual(view.rescue_hero.lbl_state.text(), "观察区")
            self.assertAlmostEqual(float(view.rescue_hero.gauge._ratio), 254.36, places=2)
            t = theme_tokens()
            self.assertIn(qss_color(t.warning),
                          view.rescue_hero.stat_dist.lbl_value.styleSheet())
            # 254.36 处于历史高位下方（65 个点里仅 3 个 <=254.36）→ 负向语义色
            self.assertIn(qss_color(t.negative),
                          view.rescue_hero.stat_pct.lbl_value.styleSheet())

            # 主图：快照/图例/开关/范围/悬停内容
            snap = view.lbl_rescue_snap.text()
            self.assertIn("平均维持担保比例", snap)
            self.assertIn("254.36%", snap)
            self.assertIn("中证全指", snap)
            legend = [str(i.get("text") or "") for i in view.rescue_legend.items()]
            self.assertIn("平均维持担保比例（%，左轴）", legend)
            self.assertIn("中证全指（右轴，点位）", legend)
            for z in ("≤230% 高压力", "230~240% 压力敏感", "240~260% 观察", ">260% 缓冲"):
                self.assertIn(z, legend)
            self.assertTrue(view.btn_rescue_benchmark.isEnabled())
            self.assertTrue(view.btn_rescue_benchmark.isChecked())
            view.btn_rescue_benchmark.setChecked(False)
            app.processEvents()
            self.assertFalse(view.rescue_chart._bench_on)
            legend_off = [str(i.get("text") or "") for i in view.rescue_legend.items()]
            self.assertNotIn("中证全指（右轴，点位）", legend_off)
            view.btn_rescue_benchmark.setChecked(True)
            app.processEvents()
            self.assertTrue(view.rescue_chart._bench_on)
            view.btn_rescue_episodes.setChecked(False)
            app.processEvents()
            self.assertFalse(view.rescue_chart._episodes_on)
            view.btn_rescue_episodes.setChecked(True)
            app.processEvents()
            self.assertTrue(view.rescue_chart._episodes_on)
            view._rescue_range_btns["1y"].click()
            app.processEvents()
            self.assertEqual(view.rescue_chart._range, "1y")
            view._rescue_range_btns["5y"].click()
            app.processEvents()
            self.assertEqual(view.rescue_chart._range, "5y")
            tip = view.rescue_chart._tooltip_html(24)
            self.assertIn("平均担保比例", tip)
            self.assertIn("236.00%", tip)
            self.assertIn("融资余额", tip)
            self.assertIn("压力区段", tip)

            # 区段表与动态池说明
            self.assertEqual(view.rescue_table.row_count(), 1)
            row = view.rescue_table.rows_data()[0]
            self.assertAlmostEqual(row["net_20d_yi"], 60.0)
            self.assertAlmostEqual(row["amount_x"], 3.0)
            self.assertIn("当前 2 只", view.lbl_rescue_ep_sub.text())
            self.assertIn("池成员变更后自动重算", view.lbl_rescue_ep_sub.text())
            self.assertTrue(view.lbl_rescue_details.isHidden())
            view.btn_rescue_details.click()
            app.processEvents()
            self.assertFalse(view.lbl_rescue_details.isHidden())
            self.assertIn("机制链条", view.lbl_rescue_details.text())
            # 注记空态（独立于自动区段）
            self.assertEqual(view.rescue_notes_panel.list.count(), 0)
            self.assertFalse(view.rescue_notes_panel.lbl_empty.isHidden())
            self.assertTrue(view.rescue_notes_panel.list.isHidden())
            # 强制绘制（捕获自绘异常）
            app.processEvents()
            self.assertFalse(view.rescue_chart.grab().isNull())
            self.assertEqual(view.lbl_tabs_meta.text()[:4], "救市监测")
        finally:
            view.close()
            view.deleteLater()

    def test_dynamic_pool_notes_conflict_and_corrupt_fallback(self):
        view = self._open_rescue()
        try:
            # 基准状态（池 2 只）
            ep_before = json.dumps(view._rescue_data["table_episodes"],
                                   ensure_ascii=False, sort_keys=True)
            # 池停用 159915 → 自动失效重算
            pool = load_pool()
            pool[1]["enabled"] = False
            save_pool(pool)
            view._load_rescue_data(force=True)
            self.assertTrue(_wait_until(lambda: not view._rescue_loading))
            app.processEvents()
            self.assertEqual(view._rescue_data["pool"]["count"], 1)
            row2 = view.rescue_table.rows_data()[0]
            self.assertAlmostEqual(row2["net_20d_yi"], 20.0)
            self.assertAlmostEqual(row2["amount_x"], 1.0)
            self.assertIn("当前 1 只", view.lbl_rescue_ep_sub.text())
            ep_after_pool = json.dumps(view._rescue_data["table_episodes"],
                                       ensure_ascii=False, sort_keys=True)
            self.assertNotEqual(ep_after_pool, ep_before)

            # 公开事件注记：同日多条、与自动区段同日，不影响区段
            n1 = add_note(self.ep_start, "同日事件注记", source="公开公告")
            n2 = add_note(self.ep_start, "同日第二条")
            self.assertIsNotNone(n1)
            self.assertIsNotNone(n2)
            view._on_rescue_notes_changed()
            self.assertTrue(_wait_until(lambda: not view._rescue_loading))
            app.processEvents()
            self.assertEqual(view.rescue_notes_panel.list.count(), 2)
            self.assertFalse(view.rescue_notes_panel.list.isHidden())
            self.assertTrue(view.rescue_notes_panel.lbl_empty.isHidden())
            self.assertEqual(
                json.dumps(view._rescue_data["table_episodes"],
                           ensure_ascii=False, sort_keys=True),
                ep_after_pool)
            self.assertEqual(view.rescue_table.row_count(), 1)

            # 注记文件损坏：页面仍 ok、自动区段不变、错误提示可见、列表隐藏
            with open(notes_path(), "w", encoding="utf-8") as fh:
                fh.write("{{{not json")
            view._load_rescue_data(force=True)
            self.assertTrue(_wait_until(lambda: not view._rescue_loading))
            app.processEvents()
            self.assertTrue(view._rescue_data.get("ok"))
            self.assertEqual(view._rescue_data.get("notes"), [])
            self.assertEqual(view.rescue_notes_panel.list.count(), 0)
            self.assertTrue(view.rescue_notes_panel.list.isHidden())
            self.assertFalse(view.rescue_notes_panel.lbl_error.isHidden())
            self.assertIn("读取失败", view.rescue_notes_panel.lbl_error.text())
            self.assertEqual(
                json.dumps(view._rescue_data["table_episodes"],
                           ensure_ascii=False, sort_keys=True),
                ep_after_pool)

            # 注记对话框：标题必填校验 + 正常取值
            dlg = RescueNoteDialog(default_date=self.ep_start)
            dlg.edit_title.setText("   ")
            dlg._on_accept()
            self.assertEqual(dlg.values(), {})
            self.assertFalse(dlg.lbl_error.isHidden())
            dlg.edit_title.setText("汇金公告买入")
            dlg.edit_source.setText("公开公告")
            dlg.edit_note.setText("备注")
            dlg._on_accept()
            self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
            vals = dlg.values()
            self.assertEqual(vals["date"], self.ep_start)
            self.assertEqual(vals["title"], "汇金公告买入")
            self.assertEqual(vals["source"], "公开公告")
            dlg.deleteLater()
        finally:
            view.close()
            view.deleteLater()

    def test_dark_theme_and_worker(self):
        view = self._open_rescue()
        try:
            set_theme("dark")
            view.apply_theme()
            app.processEvents()
            self.assertFalse(view.rescue_chart.grab().isNull())
            # 深色下 Hero 语义色仍按 token 重绘
            t = theme_tokens()
            self.assertIn(qss_color(t.warning),
                          view.rescue_hero.stat_dist.lbl_value.styleSheet())
            set_theme("light")
            view.apply_theme()
            app.processEvents()
            self.assertFalse(view.rescue_chart.grab().isNull())
        finally:
            view.close()
            view.deleteLater()

        # 刷新 Worker：成功/失败信号（不联网）
        ok_res = {"ok": True, "rows": 66, "added": 1,
                  "latest_date": "2026-10-30", "latest_ratio": 254.36,
                  "fetched_at": "2026-12-20 10:00:00", "reason": ""}
        with mock.patch.object(worker_mod, "refresh_rescue_data",
                               return_value=ok_res) as fn:
            got, errs = [], []
            w = RescueRefreshWorker()
            w.finished.connect(got.append)
            w.failed.connect(errs.append)
            w.start()
            self.assertTrue(w.wait(3000))
            app.processEvents()
            self.assertEqual(errs, [])
            self.assertEqual(got, [ok_res])
            fn.assert_called_once()
        with mock.patch.object(worker_mod, "refresh_rescue_data",
                               side_effect=RuntimeError("boom")):
            errs2 = []
            w2 = RescueRefreshWorker()
            w2.failed.connect(errs2.append)
            w2.start()
            self.assertTrue(w2.wait(3000))
            app.processEvents()
            self.assertEqual(errs2, ["boom"])


if __name__ == "__main__":
    unittest.main()
