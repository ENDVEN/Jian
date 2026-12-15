import unittest

import pandas as pd
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton, QScrollArea

from ui.views.param_sweep import ParamSweepView
from ui.widgets.sweep_comp_timeline import HEAD_H, ROW_H, CompositionTimeline
from ui.widgets.sweep_range_style import PresetButton as _PresetButton


class TestSweepUX(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.page = ParamSweepView(None)
        self.page.set_panel_collapsed(False)
        self.page.resize(1200, 900)
        self.page.show()
        self.app.processEvents()

    def tearDown(self):
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()

    def test_interval_entry_and_new_defaults(self):
        page = self.page
        self.assertEqual(page.form.btn_interval_detail.text(), "区间详情")
        self.assertTrue(page.form.btn_recut.text().startswith("⟳"))
        self.assertTrue(page.btn_recut.isVisibleTo(page))
        self.assertIsNotNone(page._range_dialog)
        self.assertIs(page.timeline.window(), page._range_dialog)
        self.assertEqual(page.charts.view_key(), "heatmap")
        self.assertTrue(page._pool_card.isHidden())
        self.assertGreaterEqual(page.cost_spins[0].minimumWidth(), 92)
        self.assertTrue(page.table.isColumnHidden(3))
        self.assertTrue(page.table.isColumnHidden(4))
        self.assertTrue(page.table.isColumnHidden(7))
        self.assertTrue(page.table.isColumnHidden(8))
        page.btn_metrics.click()
        self.assertFalse(page.table.isColumnHidden(8))
        self.assertEqual(page.btn_metrics.text(), "收起指标")
        self.assertEqual(len(page.charts._cards), 4)
        self.assertEqual(page.charts._stack.count(), 4)
        self.assertTrue(page.charts.scatter.ALLOW_WHEEL_ZOOM)
        form_scroll = page.form.findChild(QScrollArea)
        self.assertIsNotNone(form_scroll)
        self.assertFalse(form_scroll.horizontalScrollBar().isVisible())

    def test_cost_inputs_fit_in_narrow_window(self):
        page = self.page
        page.resize(900, 800)
        self.app.processEvents()
        for spin in page.cost_spins:
            self.assertGreaterEqual(spin.width(), 92)
        self.assertTrue(page.btn_cost.isVisibleTo(page))

    def test_chart_cards_fall_back_when_window_narrows(self):
        page = self.page
        page.resize(1600, 1000)
        page.chart_empty.hide()
        page.charts.show()
        page.scatter.show()
        page.heatmap.show()
        self.app.processEvents()
        self.assertFalse(page.charts._compact)
        self.assertEqual(len([c for c in page.charts._cards.values()
                              if c.isVisibleTo(page)]), 4)
        page.resize(1000, 900)
        self.app.processEvents()
        self.assertTrue(page.charts._compact)
        self.assertTrue(page.charts._chip_widget.isVisibleTo(page))
        self.assertEqual(len([c for c in page.charts._cards.values()
                              if c.isVisibleTo(page)]), 1)
        page.charts.show_view("scatter")
        self.app.processEvents()
        self.assertTrue(page.scatter.isVisibleTo(page))
        # 手动覆盖：窄窗也能强制四图；恢复自动后回到单图。
        page.charts._mode_box.setCurrentIndex(
            page.charts._mode_box.findData("four"))
        self.app.processEvents()
        self.assertFalse(page.charts._compact)
        page.charts._mode_box.setCurrentIndex(
            page.charts._mode_box.findData("auto"))
        self.app.processEvents()
        self.assertTrue(page.charts._compact)

    def test_pool_result_only_in_portfolio_mode(self):
        page = self.page
        page._on_pool_mode_changed(True)
        self.app.processEvents()
        self.assertTrue(page._pool_card.isVisibleTo(page))
        page._on_pool_mode_changed(False)
        self.app.processEvents()
        self.assertFalse(page._pool_card.isVisibleTo(page))

    def test_candidate_table_defaults_to_five_rows(self):
        page = self.page
        page.table.setRowCount(7)
        page._apply_table_rows()
        self.assertFalse(page.table.isRowHidden(0))
        self.assertFalse(page.table.isRowHidden(4))
        self.assertTrue(page.table.isRowHidden(5))
        self.assertTrue(page.table.isRowHidden(6))
        page.btn_more.click()
        self.assertFalse(page.table.isRowHidden(6))

    @staticmethod
    def _fake_payload(preset_count: int = 2):
        segs = [
            {"regime": "sideways", "start": "2024-01-02", "end": "2024-03-01", "n_days": 43},
            {"regime": "up", "start": "2024-03-04", "end": "2024-05-31", "n_days": 65},
            {"regime": "sideways", "start": "2024-06-03", "end": "2024-08-30", "n_days": 64},
        ]
        presets = []
        for i in range(preset_count):
            presets.append({
                "key": "sideways>sideways", "label": f"震荡箱体里调 · 下一段震荡箱体里验 {i}",
                "is_start": "2024-01-02", "is_end": "2024-03-01",
                "oos_start": "2024-06-03", "oos_end": "2024-08-30",
                "default": i == 0,
            })
        idx = pd.date_range("2023-12-01", periods=220, freq="B")
        closes = pd.Series([3000.0 + i for i in range(220)], index=idx)
        return {"params": {"window": 60}, "segments": segs, "presets": presets}, closes

    def test_range_dialog_preview_apply_and_overwrite_warning(self):
        page = self.page
        dlg = page._range_dialog
        payload, closes = self._fake_payload()
        dlg.set_payload(payload, closes)
        page.form.select_custom()
        page.form.set_dates("2024-01-02", "2024-03-01",
                            "2024-06-03", "2024-08-30")
        dlg.sync_from_page()
        before = page.form.interval()
        # 点色带只预览，不改左栏
        dlg.chart.segment_picked.emit("2024-03-04", "2024-05-31",
                                      "2024-06-03", "2024-08-30")
        self.app.processEvents()
        self.assertEqual(page.form.interval(), before)
        self.assertEqual(dlg._preview, ("2024-03-04", "2024-05-31",
                                        "2024-06-03", "2024-08-30"))
        # 已用过的验证区间：提示但允许应用
        dlg._used_count_for = lambda *_a: 2
        dlg._update_selection_summary()
        self.assertFalse(dlg.lbl_used_warn.isHidden())
        self.assertIn("2 次", dlg.lbl_used_warn.text())
        dlg._apply()
        self.app.processEvents()
        iv = page.form.interval()
        self.assertEqual((iv.is_start, iv.is_end, iv.oos_start, iv.oos_end),
                         ("2024-03-04", "2024-05-31", "2024-06-03", "2024-08-30"))

    def test_presets_more_expand_and_cap_ten(self):
        dlg = self.page._range_dialog
        payload, closes = self._fake_payload(preset_count=12)
        dlg.set_payload(payload, closes)
        dlg._sync_from_page()
        dlg._expanded.clear()
        dlg._rebuild_presets()
        btns = [b for b in dlg.preset_host.findChildren(_PresetButton)]
        self.assertEqual(len(btns), 2)
        more = [b for b in dlg.preset_host.findChildren(QPushButton)
                if b.objectName() == "PresetMore"]
        self.assertEqual(len(more), 1)
        self.assertIn("共 10 条", more[0].text())
        more[0].click()
        self.app.processEvents()
        btns = [b for b in dlg.preset_host.findChildren(_PresetButton)]
        self.assertEqual(len(btns), 10)
        more = [b for b in dlg.preset_host.findChildren(QPushButton)
                if b.objectName() == "PresetMore"]
        self.assertEqual(more[0].text(), "收起")

    def test_range_chart_handle_drag_previews_only(self):
        page = self.page
        dlg = page._range_dialog
        payload, closes = self._fake_payload()
        dlg.set_payload(payload, closes)
        page.form.select_custom()
        page.form.set_dates("2024-01-02", "2024-03-01",
                            "2024-06-03", "2024-08-30")
        dlg.sync_from_page()
        dlg.resize(1180, 820)
        dlg.show()
        self.app.processEvents()
        chart = dlg.chart
        chart.grab()
        handles = dict(chart._handle_boxes)
        self.assertIn("is_end", handles)
        pos = handles["is_end"].center().toPoint()
        QTest.mousePress(chart, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, pos)
        QTest.mouseMove(chart, pos + QPoint(-80, 0), 20)
        # 拖动中必须真的重绘一次（覆盖 drag 日期浮标的绘制分支，防 setFont 类型错）
        chart.repaint()
        QTest.mouseRelease(chart, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, pos + QPoint(-80, 0))
        self.app.processEvents()
        self.assertNotEqual(dlg._preview[1], "2024-03-01")
        self.assertLess(dlg._preview[1], "2024-03-01")
        # 拖手柄也只改预览；左栏保持原区间
        iv = page.form.interval()
        self.assertEqual((iv.is_start, iv.is_end, iv.oos_start, iv.oos_end),
                         ("2024-01-02", "2024-03-01", "2024-06-03", "2024-08-30"))
        dlg.hide()

    def test_comp_detail_text_on_selected_member(self):
        dlg = self.page._range_dialog
        dlg._mode = "portfolio"
        dlg._portfolio = {"name": "演示组合", "members": [], "changes": []}
        dlg._preview = ("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05")
        dlg._comp_calendar = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
        dlg._comp_base_rows = [{
            "symbol": "600519", "name": "贵州茅台", "weight": 60,
            "start": "2024-01-02", "end": "2024-01-03", "n_days": 2, "gaps": ()}]
        dlg._comp_dates_map = {"600519": ["2024-01-02", "2024-01-03"]}
        dlg._comp_selected = "600519"
        dlg._update_comp_detail()
        self.assertFalse(dlg.comp_detail.isHidden())
        txt = dlg.comp_detail.text()
        self.assertIn("贵州茅台", txt)
        self.assertIn("样本外缺 2 天", txt)
        self.assertIn("缺口：无", txt)

    def test_comp_timeline_click_emits_symbol(self):
        tl = CompositionTimeline()
        cal = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
        rows = [{"symbol": "600519", "name": "贵州茅台", "weight": 60,
                 "start": "2024-01-02", "end": "2024-01-05", "n_days": 4,
                 "gaps": (), "missing_is": 0, "missing_oos": 0,
                 "missing_ranges_is": [], "missing_ranges_oos": []},
                {"symbol": "000001", "name": "平安银行", "weight": 40,
                 "start": "2024-01-02", "end": "2024-01-03", "n_days": 2,
                 "gaps": (), "missing_is": 0, "missing_oos": 1,
                 "missing_ranges_is": [], "missing_ranges_oos": [("2024-01-05", "2024-01-05")]}]
        tl.set_data(rows, cal, [], ("2024-01-02", "2024-01-03",
                                    "2024-01-04", "2024-01-05"))
        got = []
        tl.member_selected.connect(got.append)
        tl.resize(600, 200)
        tl.show()
        self.app.processEvents()
        QTest.mouseClick(tl.canvas, Qt.MouseButton.LeftButton,
                         pos=QPoint(30, HEAD_H + ROW_H + 10))
        self.app.processEvents()
        self.assertEqual(got, ["000001"])
        tl.close()


if __name__ == "__main__":
    unittest.main()
