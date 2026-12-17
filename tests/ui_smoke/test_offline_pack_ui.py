import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import pandas as pd
from PyQt6.QtWidgets import QApplication, QLabel

from data import data_pack as dp
from data import pack_adapters as ad
from ui.dialogs.offline_pack import FirstRunPackDialog, OfflinePackDialog

ROOT = Path(__file__).resolve().parents[2]


def _seed_source(roots):
    os.makedirs(roots.lake_root, exist_ok=True)
    folder = os.path.join(roots.lake_root, "kline", "daily")
    os.makedirs(folder, exist_ok=True)
    pd.DataFrame({
        "date": pd.to_datetime(["2024-01-02", "2024-01-03"]),
        "open": [10.0, 10.1], "high": [10.5, 10.6], "low": [9.5, 9.6],
        "close": [10.0, 10.2], "volume": [1000.0, 1100.0],
        "symbol": ["000001", "000001"], "amount": [10000.0, 11000.0],
    }).to_parquet(os.path.join(folder, "000001.parquet"), index=False)
    with open(os.path.join(roots.user_data_dir, "trade_calendar.json"),
              "w", encoding="utf-8") as f:
        json.dump({"dates": ["2024-01-02", "2024-01-03"]}, f)


class TestOfflinePackUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jian_pack_ui_")
        self.src = ad.PackRoots.for_user(os.path.join(self.tmp.name, "src"))
        os.makedirs(self.src.user_data_dir, exist_ok=True)
        _seed_source(self.src)
        self.pack = os.path.join(self.tmp.name, "demo.jianpack")
        dp.build_pack(self.pack, asset_keys=["kline_daily", "trade_calendar"],
                      roots=self.src, pack_type="test", pack_version="t1",
                      overwrite=True)
        self.dst = ad.PackRoots.for_user(os.path.join(self.tmp.name, "dst"))
        os.makedirs(self.dst.user_data_dir, exist_ok=True)
        self.dialog = OfflinePackDialog(roots=self.dst)

    def tearDown(self):
        try:
            self.dialog.shutdown()
            self.dialog.close()
        except Exception:
            pass
        self.tmp.cleanup()

    def _wait(self, cond, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            self.app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        self.app.processEvents()
        return bool(cond())

    def test_inspect_merge_import_and_verify_installed(self):
        self.dialog.load_pack(self.pack)
        self.assertTrue(self._wait(lambda: self.dialog._plan is not None
                                   and self.dialog._worker is None))
        self.assertTrue(self.dialog._verify.get("ok"), self.dialog._verify)
        self.assertEqual(self.dialog.asset_list.count(), 2)
        self.assertTrue(self.dialog.btn_import.isEnabled())
        self.assertIn("新增", self.dialog.lbl_plan.text())
        self.assertIn("默认合并", self.dialog.lbl_plan.text())
        got = []
        self.dialog.imported.connect(lambda rep: got.append(rep))
        self.dialog.btn_import.click()
        self.assertTrue(self._wait(lambda: bool(got) and self.dialog._worker is None))
        rep = got[0]
        self.assertTrue(rep["ok"])
        self.assertGreater(rep["new_files"], 0)
        self.assertTrue(os.path.isfile(os.path.join(
            self.dst.lake_root, "kline", "daily", "000001.parquet")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.dst.user_data_dir, "trade_calendar.json")))
        # 等导入后的自动重算预览也完成
        self._wait(lambda: self.dialog._worker is None and self.dialog._plan is not None)
        self.assertIn("导入完成", self.dialog.lbl_status.text())
        self.assertIn("已安装", self.dialog.lbl_installed.text())
        self.assertTrue(self.dialog.btn_verify.isEnabled())
        # 校验已安装完整性
        self.dialog.btn_verify.click()
        self.assertTrue(self._wait(lambda: self.dialog._worker is None
                                   and "校验通过" in self.dialog.lbl_status.text()))
        self.assertIn("校验通过", self.dialog.lbl_status.text())

    def test_overwrite_mode_recomputes_plan_and_cancels_confirm(self):
        self.dialog.load_pack(self.pack)
        self.assertTrue(self._wait(lambda: self.dialog._plan is not None
                                   and self.dialog._worker is None))
        self.dialog.radio_overwrite.setChecked(True)
        self.assertTrue(self._wait(lambda: self.dialog._worker is None
                                   and (self.dialog._plan or {}).get("mode") == "overwrite"))
        self.assertIn("覆盖模式", self.dialog.lbl_plan.text())
        # 取消确认框时不得真的导入
        from PyQt6.QtWidgets import QMessageBox
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.StandardButton.No)
        try:
            self.dialog.btn_import.click()
            self.app.processEvents()
        finally:
            QMessageBox.question = orig
        self.assertIsNone(self.dialog._imported_report)
        self.assertFalse(os.path.exists(os.path.join(
            self.dst.lake_root, "kline", "daily", "000001.parquet")))

    def test_first_run_dialog_no_url_and_choices(self):
        dlg = FirstRunPackDialog()
        texts = []
        for i in range(dlg.layout().count()):
            w = dlg.layout().itemAt(i).widget()
            if isinstance(w, QLabel):
                texts.append(w.text())
        joined = "\n".join(texts)
        self.assertIn("离线数据包", joined)
        self.assertIn("在线下载", joined)
        self.assertIn("以后再说", joined)
        self.assertNotIn("http", joined.lower())
        self.assertNotIn("github.com", joined.lower())
        self.assertEqual(dlg.btn_import.text(), "导入离线数据包")
        dlg.btn_import.click()
        self.assertEqual(dlg.choice, "import")
        dlg2 = FirstRunPackDialog()
        dlg2.btn_later.click()
        self.assertEqual(dlg2.choice, "later")

    def test_wiring_present_in_ui_sources(self):
        dm = (ROOT / "ui/views/data_manager.py").read_text(encoding="utf-8")
        mw = (ROOT / "ui/main_window.py").read_text(encoding="utf-8")
        self.assertIn("离线数据包", dm)
        self.assertIn("_open_pack_dialog", dm)
        self.assertIn("导出数据包", dm)
        self.assertIn("_open_pack_export_dialog", dm)
        self.assertIn("FirstRunPackDialog", mw)
        self.assertIn("_maybe_startup_pack_or_daily", mw)
        self.assertIn("JIAN_PACK_PROMPT", mw)

    def test_import_dialog_has_export_entry(self):
        got = []
        self.dialog.export_requested.connect(lambda: got.append(1))
        self.assertEqual(self.dialog.btn_open_export.text(), "导出本机数据包…")
        self.dialog.btn_open_export.click()
        self.assertEqual(got, [1])

    def test_export_dialog_builds_full_and_sampled_test_pack(self):
        from ui.dialogs.offline_pack_export import OfflinePackExportDialog
        dlg = OfflinePackExportDialog(roots=self.src)
        try:
            out = os.path.join(self.tmp.name, "ui_export.jianpack")
            dlg.edit_out.setText(out)
            self.assertTrue(dlg.btn_export.isEnabled())
            self.assertFalse(dlg.edit_symbols.isEnabled())
            got = []
            dlg.exported.connect(lambda r: got.append(r))
            dlg.btn_export.click()
            self.assertTrue(self._wait(lambda: bool(got) and dlg._worker is None))
            rep = got[0]
            self.assertTrue(os.path.isfile(out))
            self.assertEqual(len(rep["sha256"]), 64)
            vr = dp.verify_pack(out)
            self.assertTrue(vr.ok, vr.errors)
            self.assertEqual(set(vr.manifest["assets"]),
                             {"kline_daily", "trade_calendar"})
            self.assertIn("导出完成", dlg.lbl_status.text())
            self.assertIn(rep["sha256"], dlg.lbl_status.text())
            self.assertTrue(dlg.btn_open_folder.isEnabled())
            # test 包抽样：每资产最多 1 个主文件
            dlg.radio_test.setChecked(True)
            self.assertTrue(dlg.spin_limit.isEnabled())
            dlg.spin_limit.setValue(1)
            out2 = os.path.join(self.tmp.name, "ui_export_test.jianpack")
            dlg.edit_out.setText(out2)
            got2 = []
            dlg.exported.connect(lambda r: got2.append(r))
            dlg.btn_export.click()
            self.assertTrue(self._wait(lambda: len(got2) >= 1 and dlg._worker is None))
            vr2 = dp.verify_pack(out2)
            self.assertTrue(vr2.ok, vr2.errors)
            self.assertEqual(vr2.manifest["pack_type"], "test")
            self.assertEqual(vr2.manifest["assets"]["kline_daily"]["file_count"], 1)
        finally:
            dlg.shutdown()
            dlg.close()

    def test_first_run_prompt_logic_marks_dismissed_and_dispatches(self):
        from unittest import mock

        from ui.main_window import JianMainWindow

        empty_roots = ad.PackRoots.for_user(os.path.join(self.tmp.name, "empty_user"))
        os.makedirs(empty_roots.user_data_dir, exist_ok=True)
        calls = []

        class _FakeDialog:
            choice = "later"

            def __init__(self, *_a, **_k):
                pass

            def exec(self):
                return 0

        class _Win:
            _pack_prompt_shown = False
            _exiting = False

            class downloads:  # noqa: N801
                @staticmethod
                def is_busy():
                    return False

            def switch_to(self, page):
                calls.append(("switch", page))

            class page_data:  # noqa: N801
                @staticmethod
                def _open_pack_dialog():
                    calls.append(("open_pack", ""))

            def _maybe_auto_daily_snapshot(self):
                calls.append(("online", ""))

        win = _Win()
        with mock.patch.object(ad.PackRoots, "default", return_value=empty_roots), \
             mock.patch("ui.dialogs.offline_pack.FirstRunPackDialog", _FakeDialog), \
             mock.patch.dict(os.environ, {"JIAN_PACK_PROMPT": "1"}):
            self.assertTrue(JianMainWindow._maybe_prompt_offline_pack(win))
            self.assertTrue(dp.installed_status(empty_roots)["empty_prompt_dismissed"])
            # 已记住 dismissed ⇒ 下次启动不再弹
            win._pack_prompt_shown = False
            self.assertFalse(JianMainWindow._maybe_prompt_offline_pack(win))
            # 另一台空用户目录：选「导入」⇒ 切数据管理页 + 开离线包弹窗
            roots2 = ad.PackRoots.for_user(os.path.join(self.tmp.name, "empty_user2"))
            os.makedirs(roots2.user_data_dir, exist_ok=True)

            class _ImportDialog(_FakeDialog):
                choice = "import"

            class _ImportChecker:
                _pack_prompt_shown = False
                _exiting = False
                downloads = _Win.downloads
                switch_to = _Win.switch_to
                page_data = _Win.page_data

            with mock.patch.object(ad.PackRoots, "default", return_value=roots2), \
                 mock.patch("ui.dialogs.offline_pack.FirstRunPackDialog", _ImportDialog):
                self.assertTrue(JianMainWindow._maybe_prompt_offline_pack(_ImportChecker()))
        self.assertIn(("switch", "data"), calls)
        self.assertIn(("open_pack", ""), calls)


if __name__ == "__main__":
    unittest.main()
