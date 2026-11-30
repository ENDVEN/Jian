import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

from data.formula_store import FormulaStore
from ui.views.formula_hub import FormulaHubView
from ui.widgets.hub_flow import HubFlow


def _asset(fid, name):
    return {"id": fid, "name": name,
            "segments": [{"text": "X := C > 1", "target": "main"}],
            "params_text": "", "source": "hub",
            "created_at": "", "updated_at": ""}


def _plan(kind, pid, name):
    if kind == "backtest":
        payload = {"segments": ["X := C > 1"], "function": "X := C > 1",
                   "condition_buy": {}, "condition_sell": {}, "params_text": ""}
    else:
        payload = {"config": {"formula": "X := C > 1", "thresholds": {}}}
    return {"kind": kind, "id": pid, "name": name, "payload": payload}


class TestHubPlanContext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tabs_and_plan_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = FormulaStore(str(Path(tmp) / "formula.json"))
            store.upsert(_asset("f1", "函数 A"))
            store.upsert(_asset("f2", "函数 B"))
            plans = [_plan("backtest", "b1", "策略一"),
                     _plan("scan", "s1", "筛选一")]
            with patch("ui.widgets.hub_flow.get_formula_store", return_value=store), \
                    patch("ui.widgets.hub_flow.ensure_hub_migration", return_value=None), \
                    patch("ui.widgets.hub_flow.hub_assets.ref_map", return_value={}), \
                    patch.object(HubFlow, "_all_plans", return_value=plans):
                page = FormulaHubView(None)
                self.assertEqual(page.btn_tab_all.text(), "全部 4")
                self.assertEqual(page.btn_tab_function.text(), "函数 2")
                self.assertEqual(page.btn_tab_plan.text(), "方案 2")
                page._on_tab("plan")
                self.assertEqual(page._flow.selected_key, "plan:backtest:b1")
                self.assertEqual(page.d_name.text(), "策略一")
                page._flow.select("plan:scan:s1")
                self.assertEqual(page._flow.selected_key, "plan:scan:s1")
                self.assertEqual(page.d_name.text(), "筛选一")
                page._on_tab("function")
                self.assertTrue(page._flow.selected_key.startswith("function:"))
                self.assertIn(page.d_name.text(), ("函数 A", "函数 B"))
                page.deleteLater()


if __name__ == "__main__":
    unittest.main()
