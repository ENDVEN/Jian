import unittest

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


class TestLibraryTransferDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_export_dialog_requires_at_least_one_section(self):
        dlg = LibraryExportDialog(None, 1, 1, "A", 1, 0)
        self.assertEqual(dlg.selection()[:2], (True, True))
        self.assertEqual(dlg.selection()[2:], ('all', ''))
        dlg.cb_functions.setChecked(False)
        dlg.cb_plans.setChecked(False)
        self.assertEqual(dlg.selection()[:2], (False, False))
        dlg.deleteLater()

    def test_export_dialog_selected_scope_disabled_without_selection(self):
        dlg = LibraryExportDialog(None, 1, 1, "", 0, 0)
        self.assertFalse(dlg.cmb_scope.model().item(2).isEnabled())
        dlg.cb_encrypt.setChecked(True)
        dlg.ed_password.setText('12345678')
        dlg.ed_confirm.setText('12345678')
        self.assertEqual(dlg.selection()[3], '12345678')
        dlg.deleteLater()

    def test_import_dialog_shows_both_sections_ready(self):
        report = parse_bundle(build_bundle([_fn()], [_bt()]))
        plan = plan_import(report)
        dlg = LibraryImportDialog(None, report, plan)
        self.assertTrue(dlg.cb_functions.isEnabled())
        self.assertTrue(dlg.cb_plans.isEnabled())
        self.assertEqual(dlg.selection(), (True, True))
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
