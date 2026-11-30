import unittest

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from data.library_transfer import build_bundle, parse_bundle, plan_import
from ui.dialogs.library_transfer import LibraryExportDialog, LibraryImportDialog


def _fn():
    return {"id": "f1", "name": "A",
            "segments": [{"text": "X := C > 1", "target": "main"}],
            "params_text": "", "source": "hub",
            "created_at": "", "updated_at": ""}


def _bt():
    return {"kind": "backtest", "id": "b1", "name": "B",
            "payload": {"asset_id": "f1", "segments": ["X := C > 1"],
                        "function": "X := C > 1", "params_text": "",
                        "condition_buy": {}, "condition_sell": {},
                        "risk": {}, "index": {}, "fill": {},
                        "start_date": "", "end_date": "", "symbol": "", "note": ""}}


def _plan():
    return _bt()


class TestLibraryTransferDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_export_dialog_requires_at_least_one_section(self):
        dlg = LibraryExportDialog(None, 1, 1, "A", [_plan()])
        self.assertEqual(dlg.selection()[:2], (True, True))
        self.assertEqual(dlg.selection()[2], 'all')
        self.assertEqual(dlg.selection()[3], [("backtest", "b1")])
        self.assertEqual(dlg.selection()[4], '')
        dlg.cb_functions.setChecked(False)
        dlg.cb_plans.setChecked(False)
        self.assertEqual(dlg.selection()[:2], (False, False))
        dlg.deleteLater()

    def test_export_dialog_selected_scope_disabled_without_selection(self):
        dlg = LibraryExportDialog(None, 1, 1, "", [])
        self.assertFalse(dlg._scope_cards['selected'].isEnabled())
        dlg.cb_encrypt.setChecked(True)
        dlg.ed_password.setText('12345678')
        dlg.ed_confirm.setText('12345678')
        self.assertEqual(dlg.selection()[4], '12345678')
        dlg.deleteLater()

    def test_export_dialog_plan_subset(self):
        plans = [{"kind": "backtest", "id": "b1", "name": "B"},
                 {"kind": "scan", "id": "s1", "name": "S"}]
        dlg = LibraryExportDialog(None, 1, 1, "A", plans)
        dlg._plan_checks[0][0].setChecked(False)
        self.assertEqual(dlg.selection()[3], [("scan", "s1")])
        dlg.deleteLater()

    def test_selected_plan_scope_only_plans(self):
        plans = [{"kind": "backtest", "id": "b1", "name": "B"}]
        dlg = LibraryExportDialog(None, 5, 5, "B", plans,
                                  filtered_plan_keys={("backtest", "b1")},
                                  selected_plan_key="plan:backtest:b1",
                                  selected_kind="plan")
        dlg._choose_scope('selected')
        include_f, include_p, scope, plan_ids, _pw = dlg.selection()
        self.assertEqual((include_f, include_p, scope), (False, True, 'selected'))
        self.assertEqual(plan_ids, [("backtest", "b1")])
        dlg.deleteLater()

    def test_selected_function_scope_only_functions(self):
        plans = [{"kind": "backtest", "id": "b1", "name": "B"}]
        dlg = LibraryExportDialog(None, 5, 5, "A", plans,
                                  selected_kind="function")
        dlg._choose_scope('selected')
        include_f, include_p, scope, plan_ids, _pw = dlg.selection()
        self.assertEqual((include_f, include_p, scope), (True, False, 'selected'))
        self.assertEqual(plan_ids, [])
        dlg.deleteLater()

    def test_import_dialog_shows_both_sections_ready(self):
        report = parse_bundle(build_bundle([_fn()], [_bt()]))
        plan = plan_import(report)
        dlg = LibraryImportDialog(None, report, plan)
        self.assertTrue(dlg.cb_functions.isEnabled())
        self.assertTrue(dlg.cb_plans.isEnabled())
        self.assertEqual(dlg.selection(), (True, True))
        dlg.deleteLater()

    def test_window_can_drag_and_has_resize_grip(self):
        dlg = LibraryExportDialog(None, 1, 1, "A", [_plan()])
        dlg.show()
        self.app.processEvents()
        self.assertTrue(dlg._size_grip.isVisible())
        before = dlg.pos()
        header = dlg._drag_header
        QTest.mousePress(header, Qt.MouseButton.LeftButton, pos=QPoint(70, 20))
        QTest.mouseMove(header, QPoint(110, 40))
        QTest.mouseRelease(header, Qt.MouseButton.LeftButton, pos=QPoint(110, 40))
        self.app.processEvents()
        self.assertNotEqual(dlg.pos(), before)
        dlg.deleteLater()

    def test_broken_functions_does_not_disable_plans(self):
        bundle = build_bundle([_fn()], [_bt()])
        bundle["sections"]["functions"]["items"][0]["name"] = "tampered"
        report = parse_bundle(bundle)
        plan = plan_import(report)
        dlg = LibraryImportDialog(None, report, plan)
        self.assertFalse(dlg.cb_functions.isEnabled())
        self.assertTrue(dlg.cb_plans.isEnabled())
        self.assertEqual(dlg.selection(), (False, True))
        dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
