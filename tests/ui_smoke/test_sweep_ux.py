import unittest

from PyQt6.QtWidgets import QApplication, QScrollArea

from ui.views.param_sweep import ParamSweepView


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


if __name__ == "__main__":
    unittest.main()
